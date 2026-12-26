"""Processor, memory, disk, network, uptime and the busiest programs."""
from collections import defaultdict
import ctypes
from ctypes import wintypes
from datetime import datetime
import os
import shutil
import socket
import time

import win32api
import win32con
import win32file
import win32process

from core.computer.shell import run_powershell
from core.tools.close_application import _process_table


SAMPLE_SECONDS = 0.6
_GB = 1024 ** 3
_LIMITED_INFORMATION = 0x1000
_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel.GetTickCount64.restype = ctypes.c_ulonglong


class _Memory(ctypes.Structure):
    _fields_ = [("length", wintypes.DWORD), ("percent", wintypes.DWORD)] + [
        (name, ctypes.c_ulonglong)
        for name in ("total", "free", "page_total", "page_free", "virtual_total", "virtual_free", "extended")
    ]


def _system_times() -> tuple[int, int]:
    """Return (idle, all) processor time. The kernel time includes the idle time."""
    idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
    _kernel.GetSystemTimes(*(ctypes.byref(value) for value in (idle, kernel, user)))
    return idle.value, kernel.value + user.value


def _process_usage() -> dict[int, tuple[str, int, int]]:
    """Return {pid: (name, processor time, memory)}. Protected programs are skipped."""
    usage = {}
    for pid, (_, name) in _process_table().items():
        if pid == 0:
            continue
        try:
            handle = win32api.OpenProcess(_LIMITED_INFORMATION, False, pid)
        except win32api.error:
            continue
        try:
            times = win32process.GetProcessTimes(handle)
            memory = win32process.GetProcessMemoryInfo(handle)["PagefileUsage"]
        except win32api.error:
            continue
        finally:
            handle.Close()
        usage[pid] = (name.removesuffix(".exe"), times["KernelTime"] + times["UserTime"], memory)
    return usage


def processor_and_programs(count: int = 5) -> dict:
    """Measure for a moment. Programs with several processes are added together."""
    before, (idle, total) = _process_usage(), _system_times()
    time.sleep(SAMPLE_SECONDS)
    after, (idle_after, total_after) = _process_usage(), _system_times()
    elapsed = max(1, total_after - total)

    programs = defaultdict(lambda: [0, 0])
    for pid, (name, used, memory) in after.items():
        earlier = before.get(pid)
        # A process ID can be used again by another program
        if earlier and earlier[0] == name:
            programs[name][0] += max(0, used - earlier[1])
        programs[name][1] += memory

    def top(index):
        return sorted(programs.items(), key=lambda item: item[1][index], reverse=True)[:count]

    return {
        "processor_percent": round(100 * (1 - (idle_after - idle) / elapsed)),
        "logical_processors": os.cpu_count(),
        "most_processor": [
            {"program": name, "percent": round(100 * used / elapsed, 1)}
            for name, (used, _) in top(0) if used
        ],
        "most_memory": [
            {"program": name, "gb": round(memory / _GB, 2)} for name, (_, memory) in top(1)
        ],
    }


def memory() -> dict:
    status = _Memory(length=ctypes.sizeof(_Memory))
    _kernel.GlobalMemoryStatusEx(ctypes.byref(status))
    return {
        "used_percent": status.percent,
        "used_gb": round((status.total - status.free) / _GB, 1),
        "total_gb": round(status.total / _GB, 1),
    }


def disks() -> dict:
    result = {}
    for root in filter(None, win32api.GetLogicalDriveStrings().split("\0")):
        if win32file.GetDriveType(root) not in {win32con.DRIVE_FIXED, win32con.DRIVE_REMOVABLE}:
            continue
        try:
            usage = shutil.disk_usage(root)
        except OSError:
            continue  # An empty card reader
        result[root] = {
            "free_gb": round(usage.free / _GB, 1), "total_gb": round(usage.total / _GB, 1),
            "used_percent": round(100 * usage.used / usage.total),
        }
    return result


class _Interface(ctypes.Structure):
    _fields_ = [
        ("name", wintypes.WCHAR * 256), ("index", wintypes.DWORD), ("type", wintypes.DWORD),
        ("unused", wintypes.DWORD * 3), ("address", ctypes.c_ubyte * 8),
        ("counters", wintypes.DWORD * 16), ("description", ctypes.c_char * 256),
    ]


_CONNECTIONS = {6: "ethernet cable", 71: "wi-fi"}


def _connection(host: str) -> dict:
    """Return how the computer reaches this address, and the name of a Wi-Fi network."""
    network = ctypes.WinDLL("iphlpapi")
    index = wintypes.DWORD()
    address = int.from_bytes(socket.inet_aton(host), "little")
    if network.GetBestInterface(wintypes.DWORD(address), ctypes.byref(index)):
        return {"connection": "unknown"}
    interface = _Interface(index=index.value)
    if network.GetIfEntry(ctypes.byref(interface)):
        return {"connection": "unknown"}
    # A VPN has its own type, and hides what is below it
    result = {"connection": _CONNECTIONS.get(interface.type, "other, such as a VPN")}
    if result["connection"] == "wi-fi":
        name = run_powershell(
            f"(Get-NetConnectionProfile -InterfaceIndex {index.value}).Name", timeout=10,
        )
        result["wifi_name"] = name.get("output") or None
    return result


def internet() -> dict:
    """Open and close one connection. Nothing is sent."""
    for host in ("1.1.1.1", "8.8.8.8"):
        started = time.perf_counter()
        try:
            with socket.create_connection((host, 443), timeout=2):
                response = round((time.perf_counter() - started) * 1000)
        except OSError:
            continue
        return {"connected": True, "response_ms": response, **_connection(host)}
    return {"connected": False}


def uptime() -> dict:
    minutes = _kernel.GetTickCount64() // 60000
    return {"days": minutes // 1440, "hours": minutes % 1440 // 60, "minutes": minutes % 60}


_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def date_and_time() -> dict:
    now = datetime.now().astimezone()
    return {"date": f"{now:%Y-%m-%d}", "time": f"{now:%H:%M:%S}",
            "weekday": _WEEKDAYS[now.weekday()], "utc_offset": f"{now:%z}"}


READERS = {
    "processor_and_programs": processor_and_programs, "memory": memory, "disks": disks,
    "internet": internet, "uptime": uptime, "date_and_time": date_and_time,
}


def read_status(parts: list[str]) -> dict:
    return {part: READERS[part]() for part in (parts or READERS)}
