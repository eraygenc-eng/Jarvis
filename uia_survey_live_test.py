"""Measure how much UIA can see in open windows.

    python uia_survey_live_test.py

Read only. Window titles and element names are not printed, for privacy.
"""
import ctypes as ct
import sys
import time
from collections import Counter
from ctypes import wintypes as wt
from pathlib import PureWindowsPath

import uiautomation as auto

from core.tools.uia_control import CLICKABLE_TYPES, scan_window


def process_name(pid):
    """Ask Windows which program owns the window."""
    kernel = ct.WinDLL("kernel32")
    kernel.OpenProcess.restype = wt.HANDLE
    kernel.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel.QueryFullProcessImageNameW.argtypes = [
        wt.HANDLE, wt.DWORD, wt.LPWSTR, ct.POINTER(wt.DWORD)
    ]
    kernel.CloseHandle.argtypes = [wt.HANDLE]

    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return "?"
    try:
        size = wt.DWORD(1024)
        path = ct.create_unicode_buffer(size.value)
        if not kernel.QueryFullProcessImageNameW(handle, 0, path, ct.byref(size)):
            return "?"
        return PureWindowsPath(path.value).name
    finally:
        kernel.CloseHandle(handle)


def survey(window, max_depth):
    start = time.perf_counter()
    elements = scan_window(window, max_depth=max_depth)
    elapsed = (time.perf_counter() - start) * 1000

    clickable = [e for e in elements if e.type in CLICKABLE_TYPES]
    names = Counter(e.name.strip().casefold() for e in clickable)
    unique = sum(1 for count in names.values() if count == 1)
    return elapsed, len(elements), len(clickable), unique


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    print(f"{'Uygulama':<30}{'Derinlik':>9}{'Süre ms':>9}{'Öğe':>7}{'Tıklanır':>10}{'Tek adlı':>10}")
    for window in auto.GetRootControl().GetChildren():
        rect = window.BoundingRectangle
        if rect.width() <= 0 or rect.height() <= 0:
            continue
        app = process_name(window.ProcessId)
        for depth in (12, 25):
            try:
                ms, total, clickable, unique = survey(window, depth)
                print(f"{app[:29]:<30}{depth:>9}{ms:>9.0f}{total:>7}{clickable:>10}{unique:>10}", flush=True)
            except Exception as exc:
                print(f"{app[:29]:<30}{depth:>9}  {type(exc).__name__}", flush=True)


if __name__ == "__main__":
    main()
