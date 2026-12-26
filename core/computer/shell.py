"""Run Windows PowerShell without a window."""
import base64
import html
import os
import re
import subprocess


MAX_OUTPUT = 6000
_SECRET = re.compile(r"key|token|secret|passw|pwd|credential", re.IGNORECASE)


def _environment() -> dict:
    # Jarvis loads .env into its own environment. Commands must not see it.
    return {name: value for name, value in os.environ.items() if not _SECRET.search(name)}


def _shorten(text: str) -> str:
    text = text.strip()
    return text if len(text) <= MAX_OUTPUT else text[:MAX_OUTPUT] + "\n[output shortened]"


def _read_errors(text: str) -> str:
    """PowerShell wraps its errors in XML when no window is open."""
    if not text.startswith("#< CLIXML"):
        return text
    lines = re.findall(r'<S S="Error">(.*?)</S>', text, re.DOTALL)
    return html.unescape("".join(lines)).replace("_x000D_", "").replace("_x000A_", "\n")


def run_powershell(command: str, timeout: float = 60) -> dict:
    script = (
        "$ProgressPreference='SilentlyContinue'\n"
        "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)\n" + command
    )
    process = subprocess.Popen(
        [
            "powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-OutputFormat", "Text",
            "-EncodedCommand", base64.b64encode(script.encode("utf-16-le")).decode(),
        ],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=_environment(), creationflags=subprocess.CREATE_NO_WINDOW,
    )
    try:
        output, errors = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        # Also stop the programs that the command started
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        process.communicate()
        return {"success": False, "error": f"Stopped after {timeout:g} seconds. Some steps may have run."}

    return {
        "success": process.returncode == 0,
        "exit_code": process.returncode,
        "output": _shorten(output.decode("utf-8", "replace")),
        "errors": _shorten(_read_errors(errors.decode("utf-8", "replace"))),
    }
