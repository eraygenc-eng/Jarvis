"""Offline tests. No real assistant is started and no user folder is changed."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

if sys.platform != "win32":
    raise unittest.SkipTest("Computer control needs Windows.")

import pywintypes
import win32api
import win32con
import win32process

from core.computer import coding
from core.computer.middleware import COMPUTER_PROMPT
from core.live.background import CodingJob
from core.live.task import CURRENT, LiveTask
from core.security.policy import SecurityAction, evaluate_tool_call


DONE = 'print(json.dumps({"type": "turn.completed"}), flush=True)\n'
SAY = 'print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "bitti"}}))\n'


class CodingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.folder = self.root / coding.PROJECTS_FOLDER / "Oyun"
        known = {name: self.root / name for name in (
            "desktop", "downloads", "pictures", "music", "videos")} | {"documents": self.root}
        for target in ("core.computer.coding.known_folder", "core.computer.files.known_folder"):
            patcher = patch(target, side_effect=known.get)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def run_fake(self, code, timeout=20, project="Oyun"):
        script = self.root / "fake.py"
        script.write_text("import json, os, subprocess, sys, time\n" + code, encoding="utf-8")
        # Until the end of the test, because a background job starts later
        for name, value in (
            ("choose", ("chatgpt", "x")), ("command", [sys.executable, "-X", "utf8", str(script)]),
        ):
            patcher = patch.object(coding, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        return await coding.delegate("Yılan oyunu şöyle olsun", project, timeout=timeout)

    async def test_result_lists_the_files_that_really_changed(self):
        self.folder.mkdir(parents=True)
        (self.folder / "eski.txt").write_text("a")
        (self.folder / "ayni.txt").write_text("a")
        result = await self.run_fake(
            "open('gorev.txt', 'w', encoding='utf-8').write(sys.stdin.read())\n"
            "os.remove('eski.txt')\n" + SAY + DONE)
        self.assertTrue(result["success"], result)
        self.assertEqual(
            (result["changed_files"], result["deleted_files"], result["answer"], result["written_by"]),
            (["gorev.txt"], ["eski.txt"], "bitti", "ChatGPT"))
        prompt = (self.folder / "gorev.txt").read_text(encoding="utf-8")
        self.assertTrue(prompt.startswith("Yılan oyunu şöyle olsun"))
        self.assertIn(".env", prompt)

    async def test_failures_are_never_called_a_success(self):
        for code, error in (
            ("print('not signed in'); sys.exit(1)", "not signed in"),
            ('print(json.dumps({"type": "turn.failed", "error": {"message": "usage limit"}}))', "usage limit"),
            (SAY, "ended with code 0"),
            (DONE + "sys.exit(3)", "ended with code 3"),
        ):
            with self.subTest(code=code):
                result = await self.run_fake(code)
                self.assertFalse(result["success"])
                self.assertIn(error, result["error"])

    CHILD = (
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "open('pid.txt', 'w').write(str(child.pid))\ntime.sleep(60)"
    )

    def assert_child_is_gone(self):
        number = int((self.folder / "pid.txt").read_text())
        try:
            process = win32api.OpenProcess(win32con.PROCESS_QUERY_INFORMATION, False, number)
        except pywintypes.error:
            return
        self.assertNotEqual(win32process.GetExitCodeProcess(process), win32con.STILL_ACTIVE)

    async def test_timeout_stops_everything_it_started(self):
        result = await self.run_fake(self.CHILD, timeout=3)
        self.assertFalse(result["success"])
        self.assertIn("Stopped after", result["error"])
        self.assert_child_is_gone()

    async def test_cancel_stops_it_at_once(self):
        task = LiveTask("x", emit=lambda _: None)
        token = CURRENT.set(task)
        try:
            job = asyncio.ensure_future(self.run_fake(self.CHILD))
            pid = self.folder / "pid.txt"
            async with asyncio.timeout(15):
                while not (pid.exists() and pid.read_text()):
                    await asyncio.sleep(0.05)
            task.cancel()
            result = await asyncio.wait_for(job, 10)
        finally:
            CURRENT.reset(token)
        self.assertIn("cancelled", result["error"])
        self.assert_child_is_gone()

    async def test_session_starts_it_in_the_background(self):
        said = []
        job = CodingJob(said.append)
        token = CURRENT.set(LiveTask("x", emit=said.append, job=job))
        try:
            result = await self.run_fake(self.CHILD)
            self.assertTrue(result["started"])
            self.assertIn("still writing", job.prompt())
            pid = self.folder / "pid.txt"
            async with asyncio.timeout(15):
                while not (pid.exists() and pid.read_text()):
                    await asyncio.sleep(0.05)
            with self.assertRaisesRegex(RuntimeError, "Only one"):
                await self.run_fake(DONE)
            self.assertTrue(job.running)
            await asyncio.wait_for(job.close(), 10)
            self.assert_child_is_gone()
            self.assertIn("durdurdum", said[-1])
        finally:
            CURRENT.reset(token)

    async def test_keys_are_not_passed_on(self):
        with patch.dict("os.environ", {"OPENAI_API_KEY": "gizli", "POSTGRES_PASSWORD": "gizli"}):
            await self.run_fake("json.dump(dict(os.environ), open('env.json', 'w'))\n" + DONE)
        self.assertNotIn("gizli", (self.folder / "env.json").read_text())

    def test_protected_folders(self):
        self.assertEqual(coding.project_folder("Oyun"), self.folder)
        secret = self.root / "site"
        (secret / "api").mkdir(parents=True)
        (secret / "api" / ".env").write_text("x")
        for project in (str(secret), str(coding.PROJECT), str(coding.PROJECT / "core"), "C:\\",
                        str(Path.home()), "C:\\Windows\\System32", "documents/"):
            with self.subTest(project=project), self.assertRaises(PermissionError):
                coding.project_folder(project)
        for project in ("", "..", "../x", "a/b", str(self.root / "yok")):
            with self.subTest(project=project), self.assertRaises((ValueError, OSError)):
                coding.project_folder(project)

    def test_choice_of_the_assistant(self):
        with patch.object(coding, "find_chatgpt", return_value="codex"), \
                patch.object(coding, "find_claude", return_value=None):
            self.assertEqual(coding.choose("auto"), ("chatgpt", "codex"))
            # The user named Claude, so ChatGPT must not replace it silently
            with self.assertRaisesRegex(FileNotFoundError, "Claude Code"):
                coding.choose("claude")
        with patch.object(coding, "find_chatgpt", return_value=None), \
                patch.object(coding, "find_claude", return_value="claude"):
            self.assertEqual(coding.choose("auto"), ("claude", "claude"))

    def test_sandbox_is_always_on(self):
        chatgpt = coding.command("chatgpt", "codex", self.folder)
        self.assertEqual(chatgpt[chatgpt.index("--sandbox") + 1], "workspace-write")
        for wanted in ("--ignore-user-config", "sandbox_workspace_write.exclude_tmpdir_env_var=true"):
            self.assertIn(wanted, chatgpt)
        claude = coding.command("claude", "claude", self.folder)
        self.assertEqual(claude[claude.index("--permission-mode") + 1], "acceptEdits")
        self.assertNotRegex(" ".join(chatgpt + claude), "dangerously|bypass|danger-full")

    def test_claude_events(self):
        progress = coding.Progress("Claude")
        progress.read(json.dumps({"type": "result", "is_error": False, "result": "tamam"}))
        self.assertEqual((progress.done, progress.answer), (True, "tamam"))
        progress.read(json.dumps({"type": "result", "is_error": True, "result": "Not logged in"}))
        self.assertEqual((progress.done, progress.error), (False, "Not logged in"))

    def test_user_is_always_asked(self):
        self.assertEqual(evaluate_tool_call("coding_delegate", {}).action, SecurityAction.CONFIRM)
        self.assertIn("Write small programs yourself", COMPUTER_PROMPT)


if __name__ == "__main__":
    unittest.main()
