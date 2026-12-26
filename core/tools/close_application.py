import csv
import ctypes
import os
import re
import subprocess
import time

from ctypes import wintypes

from difflib import SequenceMatcher
from langchain_core.tools import tool

from core.tools.app_names import all_names, process_name

# Closing these would end the Windows session or hide the desktop
PROTECTED_PROCESSES = {
    "explorer.exe", "csrss.exe", "winlogon.exe", "wininit.exe", "lsass.exe",
    "services.exe", "svchost.exe", "dwm.exe", "smss.exe", "system",
    "applicationframehost.exe",
}


def _normalize_name(name: str) -> str:
    """
    Makes process names easier to compare.
    """

    name = name.lower().strip()

    if name.endswith(".exe"):
        name = name[:-4]

    return " ".join(name.split())


def _words(name: str) -> list[str]:
    """Split a name into words: "WindowsTerminal.exe" -> windows, terminal."""

    name = re.sub(r"\.exe$", "", name.strip(), flags=re.IGNORECASE)
    parts = re.findall(r"[^\W\d_]+|\d+", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name))

    return [part.lower() for part in parts]


def _match_score(query: str, candidate: str) -> float:
    """
    Returns a similarity score between application and process names.
    """

    query_words, candidate_words = _words(query), _words(candidate)

    query = _normalize_name(query)
    candidate = _normalize_name(candidate)

    if query == candidate:
        return 100

    # Compare whole words: "Codex" must not match "Code"
    if query_words and candidate_words and (
        set(query_words) <= set(candidate_words)
        or set(candidate_words) <= set(query_words)
    ):
        return 90

    return SequenceMatcher(None, query, candidate).ratio() * 100


def _get_running_processes() -> list[str]:
    """
    Returns a list of running process names on Windows.
    """

    try:
        result = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

        if result.returncode != 0:
            return []

        processes = []

        for row in csv.reader(result.stdout.splitlines()):
            if row:
                processes.append(row[0])

        return processes

    except Exception:
        return []


class _ProcessEntry(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def _process_table() -> dict[int, tuple[int, str]]:
    """
    Returns the parent ID and lowercase name of every running process.
    """

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
    kernel.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]

    processes = {}
    entry = _ProcessEntry(dwSize=ctypes.sizeof(_ProcessEntry))
    snapshot = kernel.CreateToolhelp32Snapshot(0x2, 0)

    try:
        found = kernel.Process32FirstW(snapshot, ctypes.byref(entry))

        while found:
            processes[entry.th32ProcessID] = (
                entry.th32ParentProcessID, entry.szExeFile.lower()
            )
            found = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)

    return processes


def _own_processes() -> set[str]:
    """
    Returns the programs Jarvis runs in, such as python.exe and the terminal.
    """

    names = {"python.exe", "pythonw.exe"}

    # Windows Terminal is not always a parent process of the shell
    if os.environ.get("WT_SESSION"):
        names.add("windowsterminal.exe")

    if os.environ.get("TERM_PROGRAM") == "vscode":
        names.add("code.exe")

    processes = _process_table()
    pid = os.getpid()

    # Removing each step also ends the loop when an old ID was reused
    while pid in processes:
        pid, name = processes.pop(pid)
        names.add(name)

    return names


def _application_windows(process: str) -> list[int]:
    """
    Returns the visible windows of a program.

    A Store app, such as Calculator, lives inside a frame window that belongs
    to another process, so the windows inside each frame are checked as well.
    """

    pids = {
        pid for pid, (_, name) in _process_table().items()
        if name == process.lower()
    }
    user = ctypes.WinDLL("user32")
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user.EnumChildWindows.argtypes = [wintypes.HWND, callback_type, wintypes.LPARAM]
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND, ctypes.POINTER(wintypes.DWORD)
    ]

    def belongs(window) -> bool:
        pid = wintypes.DWORD()
        user.GetWindowThreadProcessId(window, ctypes.byref(pid))
        return pid.value in pids

    windows = []

    @callback_type
    def visit(window, _):
        if not user.IsWindowVisible(window):
            return True

        class_name = ctypes.create_unicode_buffer(256)
        user.GetClassNameW(window, class_name, 256)
        found = [belongs(window)]

        if class_name.value == "ApplicationFrameWindow":
            @callback_type
            def visit_child(child, _):
                found.append(belongs(child))
                return True

            user.EnumChildWindows(window, visit_child, 0)

        if any(found):
            windows.append(window)

        return True

    user.EnumWindows(visit, 0)
    return windows


def _ask_to_close(windows: list[int]) -> None:
    """
    Does the same as pressing X, so the program can offer to save work.
    """

    user = ctypes.WinDLL("user32")
    user.PostMessageW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    ]

    for window in windows:
        user.PostMessageW(window, 0x0010, 0, 0)  # WM_CLOSE


def _find_process(application_name: str) -> str | None:
    """
    Finds the best matching running process.
    """

    processes = [
        process for process in _get_running_processes()
        if process.lower() not in PROTECTED_PROCESSES
    ]

    # The process name is the same in every language, so try it first
    known = process_name(application_name)

    for process in processes:
        if known and process.lower() == known.lower():
            return process

    # A known application that is not running must not match something similar
    if known:
        return None

    best_process = None
    best_score = 0

    for process in processes:
        score = max(
            _match_score(name, process)
            for name in all_names(application_name)
        )

        if score > best_score:
            best_score = score
            best_process = process

    # Closing is forced, so a merely similar name is not enough
    if best_process and best_score >= 90:
        return best_process

    return None


def _is_running(process: str) -> bool:
    return process.lower() in {name.lower() for name in _get_running_processes()}


def _wait_until(condition, seconds: float = 4) -> bool:
    deadline = time.monotonic() + seconds

    while not condition():
        if time.monotonic() >= deadline:
            return False

        time.sleep(0.25)

    return True


@tool
def close_application(application_name: str, force: bool = False) -> str:
    """
    Closes a running application on the user's Windows computer.

    Turkish and English names are both tried in one call.
    The application is asked to close, so it can still offer to save work.
    Use force=True only when the user explicitly asks to force it closed:
    unsaved work is lost and the user must confirm.
    """


    application_name = application_name.strip()

    if not application_name:
        return "No application name was provided."

    process = _find_process(application_name)

    if not process:
        return f"I couldn't find a running application matching '{application_name}'."

    try:
        if process.lower() in _own_processes():
            return (
                f"Not closed: Jarvis itself is running inside {process}. "
                "Tell the user to close it manually."
            )

        if force:
            subprocess.run(
                ["taskkill", "/IM", process, "/T", "/F"],
                capture_output=True,
            )

            if _wait_until(lambda: not _is_running(process)):
                return f"Closed {application_name} ({process})."

            return f"Failed to close {application_name} ({process})."

        windows = _application_windows(process)

        if not windows:
            return (
                f"{application_name} ({process}) has no open window; it only runs "
                "in the background. Ask the user before you use force."
            )

        _ask_to_close(windows)

        if not _wait_until(lambda: not _application_windows(process)):
            return (
                f"{application_name} ({process}) was asked to close but its window is "
                "still open. It may be asking to save work. Tell the user. "
                "Do not use force unless the user asks for it."
            )

        return f"Closed {application_name} ({process})."

    except Exception as error:
        return f"Failed to close {application_name}: {error}"
