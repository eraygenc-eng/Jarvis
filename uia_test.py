"""Windows UI Automation (UIA) experiment. Reads only, never clicks.

    python uia_test.py                          Scan the front window after 3 seconds
    python uia_test.py --window "Hesap"         Scan the window with "Hesap" in its title
    python uia_test.py --find "Beş"             Also look for this name
"""

import argparse
import sys
import time

import uiautomation as auto


def get_window(title):
    """Choose the window to inspect."""
    if title:
        for window in auto.GetRootControl().GetChildren():
            if title.casefold() in window.Name.casefold():
                return window
        return None

    print("3 saniye içinde incelenecek pencereye geç...")
    time.sleep(3)
    return auto.GetForegroundControl()


def list_elements(window, max_depth=12):
    """Collect named elements that are visible in the window."""
    elements = []

    for control, _ in auto.WalkControl(window, maxDepth=max_depth):
        name = control.Name
        rect = control.BoundingRectangle

        # Unnamed or invisible elements cannot be clicked
        if not name or rect.width() <= 0 or rect.height() <= 0:
            continue

        elements.append(
            {
                "name": name,
                "type": control.ControlTypeName,
                "center": (rect.xcenter(), rect.ycenter()),
                "enabled": control.IsEnabled,
            }
        )

    return elements


def find_by_name(elements, name):
    """Return all elements with this exact name. The caller chooses."""
    target = name.strip().casefold()
    return [e for e in elements if e["name"].strip().casefold() == target]


def show(element):
    state = "" if element["enabled"] else "  (pasif)"
    print(f"  {element['type']:<20} {element['name'][:45]:<45} {element['center']}{state}")


def main():
    parser = argparse.ArgumentParser(description="Jarvis UIA denemesi")
    parser.add_argument("--window", help="Pencere başlığında geçen metin")
    parser.add_argument("--find", help="Aranacak öğenin adı")
    args = parser.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    window = get_window(args.window)
    if window is None:
        print("Pencere bulunamadı.")
        return 1

    start = time.perf_counter()
    elements = list_elements(window)
    elapsed_ms = (time.perf_counter() - start) * 1000

    print(f"\nPencere : {window.Name}")
    print(f"Süre    : {elapsed_ms:.0f} ms")
    print(f"Öğe     : {len(elements)}")

    if args.find:
        matches = find_by_name(elements, args.find)
        print(f"\n'{args.find}' için {len(matches)} eşleşme:")
        for element in matches:
            show(element)
    else:
        print("\nİlk 20 öğe:")
        for element in elements[:20]:
            show(element)

    return 0


if __name__ == "__main__":
    sys.exit(main())
