"""Shut down, restart, sleep or sign out."""
import ctypes
import subprocess


# Without a delay and without /f, Windows lets programs ask about unsaved work.
_COMMANDS = {
    "shutdown": ["shutdown.exe", "/s", "/t", "0"],
    "restart": ["shutdown.exe", "/r", "/t", "0"],
    "sign_out": ["shutdown.exe", "/l"],
}


def change_power(action: str) -> dict:
    if action == "sleep":
        return {"success": bool(ctypes.windll.powrprof.SetSuspendState(False, False, False))}
    done = subprocess.run(
        _COMMANDS[action], capture_output=True, timeout=20,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return {"success": done.returncode == 0, "exit_code": done.returncode}
