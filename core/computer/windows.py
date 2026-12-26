"""Windows on the screen, lock, theme, settings pages and clipboard."""
import ctypes
from ctypes import wintypes
import os
import time
import winreg

import pyperclip
import win32api
import win32con
import win32gui
import win32process

from core.tools.app_names import all_names, process_name, simplify
from core.tools.close_application import _process_table


_dwm = ctypes.WinDLL("dwmapi")
_CLOAKED = 14
_FRAME_BOUNDS = 9
MAX_CLIPBOARD = 6000

SETTINGS_PAGES = {
    "home": "", "sound": "sound", "display": "display", "bluetooth": "bluetooth",
    "network": "network-status", "update": "windowsupdate", "apps": "appsfeatures",
    "default_apps": "defaultapps", "startup_apps": "startupapps", "storage": "storagesense",
    "power": "powersleep", "background": "personalization-background", "colors": "colors",
    "notifications": "notifications", "privacy": "privacy", "microphone": "privacy-microphone",
    "camera": "privacy-webcam", "date_time": "dateandtime", "language": "regionlanguage",
    "mouse": "mousetouchpad", "keyboard": "easeofaccess-keyboard", "accounts": "yourinfo",
    "about": "about",
}


def _is_application_window(handle: int) -> bool:
    if not win32gui.IsWindowVisible(handle) or not win32gui.GetWindowText(handle):
        return False
    style = win32gui.GetWindowLong(handle, win32con.GWL_EXSTYLE)
    if style & win32con.WS_EX_TOOLWINDOW:
        return False
    if win32gui.GetWindow(handle, win32con.GW_OWNER) and not style & win32con.WS_EX_APPWINDOW:
        return False
    # Suspended Store apps keep an invisible window
    cloaked = wintypes.DWORD()
    _dwm.DwmGetWindowAttribute(wintypes.HWND(handle), _CLOAKED, ctypes.byref(cloaked), 4)
    return not cloaked.value and win32gui.GetClassName(handle) != "Progman"


def _windows() -> list[dict]:
    """Return the open windows, the front one first."""
    handles = []
    win32gui.EnumWindows(lambda handle, _: handles.append(handle) or True, None)
    processes = _process_table()
    front = win32gui.GetForegroundWindow()
    found = []
    for handle in filter(_is_application_window, handles):
        pid = win32process.GetWindowThreadProcessId(handle)[1]
        found.append({
            "handle": handle,
            "title": win32gui.GetWindowText(handle),
            "program": processes.get(pid, (0, "unknown"))[1].removesuffix(".exe"),
            "state": "minimized" if win32gui.IsIconic(handle)
            else "maximized" if win32gui.GetWindowPlacement(handle)[1] == win32con.SW_SHOWMAXIMIZED
            else "normal",
            "in_front": handle == front,
        })
    return found


def list_windows() -> list[dict]:
    return [{key: value for key, value in window.items() if key != "handle"} for window in _windows()]


def _find(name: str, exclude: int | None = None) -> dict:
    """Find a window by a part of its title or by its program. The front one wins."""
    names = [simplify(value) for value in all_names(name)]
    process = simplify((process_name(name) or "").removesuffix(".exe"))
    if not names[0]:
        raise ValueError("Give a window title or a program name.")
    windows = [window for window in _windows() if window["handle"] != exclude]
    tests = (
        lambda w: simplify(w["title"]) in names,
        lambda w: simplify(w["program"]) in {*names, process},
        lambda w: any(value in simplify(w["title"]) for value in names),
        lambda w: any(value in simplify(w["program"]) for value in names),
    )
    for test in tests:
        for window in windows:
            if test(window):
                return window
    raise ValueError(f"No open window matches {name!r}. Open: {[w['title'] for w in windows]}")


def _bring_to_front(handle: int) -> bool:
    if win32gui.IsIconic(handle):
        win32gui.ShowWindow(handle, win32con.SW_RESTORE)
    for press_alt in (False, True):
        try:
            if press_alt:
                # Windows lets a program change the front window after a key press
                win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
                win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
            win32gui.SetForegroundWindow(handle)
        except win32gui.error:
            pass
        time.sleep(0.15)
        if win32gui.GetForegroundWindow() == handle:
            return True
    return False


def change_window(name: str, action: str) -> dict:
    window = _find(name)
    handle = window["handle"]
    if action == "focus":
        success = _bring_to_front(handle)
    else:
        command = {"minimize": win32con.SW_MINIMIZE, "maximize": win32con.SW_MAXIMIZE,
                   "restore": win32con.SW_RESTORE}[action]
        win32gui.ShowWindow(handle, command)
        time.sleep(0.15)
        state = win32gui.GetWindowPlacement(handle)[1]
        success = {
            "minimize": bool(win32gui.IsIconic(handle)),
            "maximize": state == win32con.SW_SHOWMAXIMIZED,
            "restore": state == win32con.SW_SHOWNORMAL,
        }[action]
    return {"success": success, "title": window["title"], "program": window["program"]}


def _place(handle: int, left: int, top: int, width: int, height: int) -> None:
    win32gui.ShowWindow(handle, win32con.SW_RESTORE)
    # Windows has invisible borders that would leave a gap between two windows
    outer = win32gui.GetWindowRect(handle)
    seen = wintypes.RECT()
    if _dwm.DwmGetWindowAttribute(
        wintypes.HWND(handle), _FRAME_BOUNDS, ctypes.byref(seen), ctypes.sizeof(seen)
    ):
        seen = wintypes.RECT(*outer)
    borders = (seen.left - outer[0], seen.top - outer[1], outer[2] - seen.right, outer[3] - seen.bottom)
    win32gui.SetWindowPos(
        handle, win32con.HWND_TOP, left - borders[0], top - borders[1],
        width + borders[0] + borders[2], height + borders[1] + borders[3],
        win32con.SWP_NOACTIVATE,
    )


def place_side_by_side(left: str, right: str) -> dict:
    first = _find(left)
    # "Chrome" and "Chrome" means two different windows
    second = _find(right, exclude=first["handle"])
    monitor = win32api.MonitorFromWindow(first["handle"], win32con.MONITOR_DEFAULTTONEAREST)
    x, y, x2, y2 = win32api.GetMonitorInfo(monitor)["Work"]
    half = (x2 - x) // 2
    _place(first["handle"], x, y, half, y2 - y)
    _place(second["handle"], x + half, y, x2 - x - half, y2 - y)
    return {"success": True, "left": first["title"], "right": second["title"]}


def lock_screen() -> dict:
    return {"success": bool(ctypes.windll.user32.LockWorkStation())}


_THEME_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
_THEME_VALUES = {"applications": "AppsUseLightTheme", "taskbar": "SystemUsesLightTheme"}


def read_theme() -> dict:
    result = {}
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _THEME_KEY) as key:
        for part, value in _THEME_VALUES.items():
            try:
                result[part] = "light" if winreg.QueryValueEx(key, value)[0] else "dark"
            except FileNotFoundError:
                result[part] = "light"
    return result


def set_theme(applications: str, taskbar: str) -> dict:
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _THEME_KEY, 0, winreg.KEY_SET_VALUE) as key:
        for part, mode in (("applications", applications), ("taskbar", taskbar)):
            winreg.SetValueEx(key, _THEME_VALUES[part], 0, winreg.REG_DWORD, int(mode == "light"))
    # Tell the open programs to draw themselves again
    ctypes.windll.user32.SendMessageTimeoutW(
        win32con.HWND_BROADCAST, win32con.WM_SETTINGCHANGE, 0, "ImmersiveColorSet",
        win32con.SMTO_ABORTIFHUNG, 500, None,
    )
    return read_theme()


def open_settings(page: str) -> dict:
    os.startfile("ms-settings:" + SETTINGS_PAGES[page])
    return {"success": True, "page": page}


def read_clipboard() -> dict:
    text = pyperclip.paste()
    if not text:
        return {"text": "", "note": "The clipboard is empty or holds something other than text."}
    result = {"text": text[:MAX_CLIPBOARD]}
    if len(text) > MAX_CLIPBOARD:
        result["note"] = f"Only the first {MAX_CLIPBOARD} of {len(text)} characters are shown."
    return result


def write_clipboard(text: str) -> dict:
    pyperclip.copy(text)
    return {"success": pyperclip.paste().replace("\r\n", "\n") == text.replace("\r\n", "\n")}
