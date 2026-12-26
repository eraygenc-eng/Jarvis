"""Calculate 5 + 3 in Calculator with UIA and measure the time.

    python uia_click_live_test.py

Opens Calculator if it is closed. Clears the current calculation.
"""
import subprocess
import sys
import time

from core.tools.uia_control import click_element, find_window, scan_window

TITLE = "Hesap Makinesi"
STEPS = ["Beş", "Artı", "Üç", "Eşittir"]


def display():
    window, _ = find_window(TITLE)
    texts = [e.name for e in scan_window(window)] if window else []
    return next((t for t in texts if t.startswith("Ekran değeri")), None)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if find_window(TITLE)[0] is None:
        subprocess.Popen(["calc.exe"])
        deadline = time.perf_counter() + 10
        while display() is None and time.perf_counter() < deadline:
            time.sleep(0.1)

    # Clear the last calculation. The button name can change.
    if not click_element(TITLE, "Temizle")["success"]:
        click_element(TITLE, "Girdiyi temizle")

    total = time.perf_counter()
    for name in STEPS:
        start = time.perf_counter()
        result = click_element(TITLE, name)
        print(f"{name:<8} {(time.perf_counter() - start) * 1000:6.0f} ms  {result}")
        if not result["success"]:
            return 1

    print(f"Toplam   {(time.perf_counter() - total) * 1000:6.0f} ms")
    shown = display()
    ok = shown == "Ekran değeri 8"
    print(f"{'[OK]' if ok else '[HATA]'} {shown}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
