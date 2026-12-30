"""Hand a larger coding task to ChatGPT (Codex) or Claude (Claude Code).

Both run without a window, inside one project folder. Jarvis writes small
programs itself, see the rules in core/computer/middleware.py.
"""
import asyncio
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tomllib

from core.computer.files import PROJECT, _changeable, is_secret, known_folder, resolve
from core.computer.shell import _environment
from core.live.task import current


NAMES = {"chatgpt": "ChatGPT", "claude": "Claude"}
PROJECTS_FOLDER = "Jarvis Projeleri"
TIMEOUT = 20 * 60
MAX_ANSWER = 4000
MAX_FILES = 40
# One line can hold a whole file
_LINE_LIMIT = 32 * 1024 * 1024

_SKIPPED = {".git", "node_modules", "__pycache__", ".venv", "venv"}
_BAD_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]')

RULES = """

Rules:
- Work only inside the current folder. Never read or change .env, password or key files.
- Do not commit, push, publish or install anything outside this folder.
- Nobody can answer questions. Choose sensible defaults and name them at the end.
- Run or test the result when that is possible. Say honestly what you could not test.
- Never start a web browser, also not for tests. It cannot run here and leaves files behind.
- Remove temporary test files that you created.
- Finish with a short summary in the language of the task above: what you made, how to start it and what is still open.
"""


# Find the programs

def _version(path: Path) -> list[int]:
    return [int(number) for number in re.findall(r"\d+", path.name)[:3]]


def find_chatgpt() -> str | None:
    """Codex from the PATH, or the one inside the ChatGPT extension of VS Code."""
    found = shutil.which("codex.exe")
    if found:
        return found
    extensions = Path.home() / ".vscode" / "extensions"
    for folder in sorted(extensions.glob("openai.chatgpt-*"), key=_version, reverse=True):
        for program in folder.glob("bin/*/codex.exe"):
            return str(program)
    return None


def find_claude() -> str | None:
    own = Path.home() / ".local" / "bin" / "claude.exe"
    return shutil.which("claude.exe") or (str(own) if own.is_file() else None)


def choose(assistant: str) -> tuple[str, str]:
    """Return the assistant and its program. Never replace the one the user named."""
    finders = {"chatgpt": find_chatgpt, "claude": find_claude}
    for name in finders if assistant == "auto" else [assistant]:
        program = finders[name]()
        if program:
            return name, program
    if assistant == "claude":
        raise FileNotFoundError(
            "Claude Code is not installed as a command. The Claude desktop app is not enough. "
            "The user must install Claude Code and sign in once. ChatGPT may be available."
        )
    raise FileNotFoundError(
        "Codex was not found. The user must install the ChatGPT extension in VS Code and sign in."
    )


# Project folder

def _walk(folder: Path):
    for place, folders, files in os.walk(folder):
        folders[:] = [name for name in folders if name.casefold() not in _SKIPPED]
        for name in files:
            yield Path(place, name)


def project_folder(project: str) -> Path:
    """A plain name is a project of Jarvis. Anything else must be an existing folder."""
    name = project.strip()
    if name and not _BAD_NAME.search(name) and name.strip(". ") == name:
        path = known_folder("documents") / PROJECTS_FOLDER / name
    else:
        path = resolve(name)
        if not path.is_dir():
            raise NotADirectoryError(f"Not an existing folder: {path}")

    _changeable(path)
    if PROJECT in (path.resolve(), *path.resolve().parents):
        raise PermissionError("Jarvis does not let another program change its own code.")
    if is_secret(path) or (path.is_dir() and any(is_secret(file) for file in _walk(path))):
        raise PermissionError(
            "This folder holds .env, password or key files, so it was not given to another program."
        )
    return path


def _snapshot(folder: Path) -> dict[str, tuple]:
    files = {}
    for path in _walk(folder):
        try:
            info = path.stat()
        except OSError:
            continue
        files[path.relative_to(folder).as_posix()] = (info.st_mtime_ns, info.st_size)
    return files


# Commands

def _sandbox_type() -> str:
    """Use the Windows sandbox that the user set up in Codex."""
    try:
        text = (Path.home() / ".codex" / "config.toml").read_text(encoding="utf-8")
        value = tomllib.loads(text)["windows"]["sandbox"]
    except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError):
        value = None
    return value if value in {"elevated", "unelevated"} else "unelevated"


def command(assistant: str, program: str, folder: Path) -> list[str]:
    if assistant == "claude":
        return [
            program, "-p", "--output-format", "stream-json", "--verbose",
            # Files in the folder can be changed. Everything else that needs a
            # permission is refused, because nobody can answer.
            "--permission-mode", "acceptEdits", "--strict-mcp-config",
            "--setting-sources", "project", "--no-session-persistence",
        ]
    return [
        program, "exec", "--json", "--ephemeral", "--skip-git-repo-check", "--color", "never",
        # Without the user's settings no plugin, such as Gmail, is loaded
        "--ignore-user-config", "--effort", "medium",
        # Only the project folder is writable. The temporary folder is not, and
        # there is no internet. Checked on this computer on 2026-12-29.
        "--sandbox", "workspace-write", "-c", f'windows.sandbox="{_sandbox_type()}"',
        "-c", 'approval_policy="never"',
        "-c", "sandbox_workspace_write.exclude_tmpdir_env_var=true",
        "-c", "sandbox_workspace_write.exclude_slash_tmp=true",
        "-C", str(folder), "-",
    ]


# Output

class Progress:
    """Read the events of either program."""

    def __init__(self, name: str):
        self.name = name
        self.answer = ""
        self.done = False
        self.error = ""

    def read(self, line: str) -> None:
        try:
            event = json.loads(line)
        except ValueError:
            event = None
        if not isinstance(event, dict):
            # A plain line is a message of the program itself
            self.error = line.strip()[-500:] or self.error
            return

        kind = event.get("type")
        item = event.get("item") if isinstance(event.get("item"), dict) else {}
        if kind == "item.completed" and item.get("type") == "agent_message":
            self.answer = str(item.get("text", ""))
        elif kind == "item.started" and item.get("type") == "command_execution":
            self._show("komut çalıştırıyor")
        elif kind == "item.completed" and item.get("type") == "file_change":
            self._show("dosyaları yazıyor")
        elif kind == "turn.completed":
            self.done = True
        elif kind in {"turn.failed", "error"}:
            detail = event.get("error") or event.get("message") or event
            self.error = str(detail.get("message", detail) if isinstance(detail, dict) else detail)[-500:]
        elif kind == "assistant":
            content = (event.get("message") or {}).get("content") or []
            if any(isinstance(b, dict) and b.get("name") in {"Write", "Edit"} for b in content):
                self._show("dosyaları yazıyor")
        elif kind == "result":
            self.answer = str(event.get("result", ""))
            self.done = not event.get("is_error")
            if event.get("is_error"):
                self.error = self.answer[-500:]

    def _show(self, step: str) -> None:
        # The live session repeats this activity after a silent period
        task = current()
        if task is not None:
            task.activity = f"{self.name} kod üzerinde çalışıyor, şu an {step}"


async def _stop(process) -> None:
    """Also stop the programs that the assistant started."""
    if process.returncode is None:
        await asyncio.to_thread(
            subprocess.run, ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    await process.wait()


async def _run(arguments: list[str], prompt: str, folder: Path, progress: Progress, timeout: float):
    """Return the exit code, "cancelled" or "timeout"."""
    process = await asyncio.create_subprocess_exec(
        *arguments, cwd=folder, env=_environment(), limit=_LINE_LIMIT,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW,
    )

    async def talk():
        try:
            process.stdin.write(prompt.encode("utf-8"))
            await process.stdin.drain()
            process.stdin.close()
        except ConnectionError:
            pass  # The program ended early. Its output says why.
        async for line in process.stdout:
            progress.read(line.decode("utf-8", "replace"))
        return await process.wait()

    task = current()
    work = asyncio.ensure_future(talk())
    waiting = {work}
    if task is not None:
        waiting.add(asyncio.ensure_future(task.wait_until_stopped()))
    try:
        await asyncio.wait(waiting, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
        if work.done():
            return work.result()
        return "cancelled" if task is not None and task.stopped else "timeout"
    finally:
        await _stop(process)
        for future in waiting:
            future.cancel()
        await asyncio.gather(*waiting, return_exceptions=True)


async def delegate(
    task_text: str, project: str, assistant: str = "auto", timeout: float = TIMEOUT,
) -> dict:
    if not task_text.strip():
        raise ValueError("Describe the coding task.")
    assistant, program = choose(assistant)
    folder = await asyncio.to_thread(project_folder, project)
    name = NAMES[assistant]

    def work():
        return _work(task_text, folder, assistant, program, timeout)

    task = current()
    if task is None or task.job is None:
        return await work()

    # In a session the job continues while Jarvis takes other requests
    task.job.start(name, str(folder), work)
    return {
        "started": True, "written_by": name, "folder": str(folder),
        "next": "The job runs in the background and nothing is finished yet. Tell the user briefly "
                "that it started, that Jarvis will report the result by itself, that other requests "
                "are welcome meanwhile, and that 'kod görevini iptal et' stops it. Do not wait for it.",
    }


async def _work(task_text: str, folder: Path, assistant: str, program: str, timeout: float) -> dict:
    folder.mkdir(parents=True, exist_ok=True)
    before = await asyncio.to_thread(_snapshot, folder)
    name = NAMES[assistant]
    progress = Progress(name)
    code = await _run(
        command(assistant, program, folder), task_text.strip() + RULES, folder, progress, timeout,
    )

    after = await asyncio.to_thread(_snapshot, folder)
    changed = sorted(path for path, state in after.items() if before.get(path) != state)
    result = {
        "success": code == 0 and progress.done,
        "written_by": name,
        "folder": str(folder),
        # Compared on the disk, not taken from the answer
        "changed_files": changed[:MAX_FILES],
        "changed_file_count": len(changed),
        "deleted_files": sorted(before.keys() - after.keys())[:MAX_FILES],
        "answer": progress.answer[:MAX_ANSWER],
    }
    if code == "cancelled":
        result["error"] = "The user cancelled it. The files may be incomplete."
    elif code == "timeout":
        result["error"] = f"Stopped after {timeout / 60:g} minutes. The files may be incomplete."
    elif not result["success"]:
        result["error"] = progress.error or f"{name} ended with code {code}."
    return result
