"""Find and press Windows UI elements by name, without a vision model."""
import time
from dataclasses import dataclass
from typing import Any

import uiautomation as auto

from core.tools.app_names import all_names
from core.tools.desktop_control import click_mouse


# Only these element types can be a click target. A button often contains
# a text element with the same name, which must not count as a second match.
CLICKABLE_TYPES = {
    "ButtonControl",
    "CheckBoxControl",
    "ComboBoxControl",
    "EditControl",
    "HyperlinkControl",
    "ListItemControl",
    "MenuItemControl",
    "RadioButtonControl",
    "SplitButtonControl",
    "TabItemControl",
    "TreeItemControl",
}


@dataclass(frozen=True)
class UiElement:
    name: str
    type: str
    center: tuple[int, int]
    enabled: bool
    control: Any = None
    # Position in the UI tree: the numbers of all parents, then its own.
    path: tuple[int, ...] = ()


def _same(left: str, right: str) -> bool:
    return left.strip().casefold() == right.strip().casefold()


def find_window(title: str):
    """Return (window, error). An exact title wins over a partial one."""
    if not title.strip():
        return None, "window_title_missing"

    windows = [w for w in auto.GetRootControl().GetChildren() if w.Name]
    names = all_names(title.strip())
    matches = [w for w in windows if any(_same(w.Name, n) for n in names)]

    # Try one language at a time, starting with the name that was given.
    for name in names:
        if matches:
            break
        matches = [w for w in windows if name.casefold() in w.Name.casefold()]

    if not matches:
        return None, "window_not_found"
    if len(matches) > 1:
        return None, "window_ambiguous"
    return matches[0], None


def scan_window(window, max_depth: int = 12) -> list[UiElement]:
    """Read every named element that takes up space on the screen."""
    elements = []
    path: tuple[int, ...] = ()

    for number, (control, depth) in enumerate(
        auto.WalkControl(window, maxDepth=max_depth)
    ):
        # Depth starts at 1, so keep the parents and replace the rest.
        path = (*path[:depth - 1], number)
        name = control.Name
        rect = control.BoundingRectangle

        if not name or rect.width() <= 0 or rect.height() <= 0:
            continue

        elements.append(UiElement(
            name=name,
            type=control.ControlTypeName,
            center=(rect.xcenter(), rect.ycenter()),
            enabled=control.IsEnabled,
            control=control,
            path=path,
        ))

    return elements


def _contains(outer: UiElement, inner: UiElement) -> bool:
    depth = len(outer.path)
    return 0 < depth < len(inner.path) and inner.path[:depth] == outer.path


def _merge_nested(matches: list[UiElement]) -> list[UiElement]:
    """Treat a wrapper and the same-named element inside it as one target."""
    # In Paint and Notepad the menu item opens the menu. The button inside it
    # reports a successful press but does nothing, so the menu item must win.
    menus = [e for e in matches if e.type == "MenuItemControl"]
    matches = [
        e for e in matches if not any(_contains(menu, e) for menu in menus)
    ]
    # In other wrappers, such as list items, the inner element is the target.
    return [
        e for e in matches if not any(_contains(e, other) for other in matches)
    ]


def choose_target(elements: list[UiElement], name: str):
    """Return (element, error). Never guess between several matches."""
    matches = [
        e for e in elements
        if e.type in CLICKABLE_TYPES and _same(e.name, name)
    ]

    if not matches:
        return None, "element_not_found"

    matches = _merge_nested(matches)
    if len(matches) > 1:
        return None, "element_ambiguous"
    if not matches[0].enabled:
        return None, "element_disabled"
    return matches[0], None


def _press(window, element: UiElement) -> str:
    """Press the element and return the method that was used."""
    # Ask Windows to press it directly. The mouse does not move.
    for pattern_id, action in (
        (auto.PatternId.InvokePattern, "Invoke"),
        (auto.PatternId.TogglePattern, "Toggle"),
        (auto.PatternId.SelectionItemPattern, "Select"),
    ):
        pattern = element.control.GetPattern(pattern_id)
        if pattern is not None:
            if not getattr(pattern, action)(waitTime=0):
                raise RuntimeError(f"Windows rejected {action}.")
            return action.lower()

    # Otherwise use the mouse, but only if this window is really at that point.
    window.SetActive(waitTime=0.1)
    x, y = element.center
    hit = auto.ControlFromPoint(x, y)
    top = hit.GetTopLevelControl() if hit else None

    if top is None or top.NativeWindowHandle != window.NativeWindowHandle:
        raise RuntimeError("Another window covers the element.")

    click_mouse(x, y)
    return "mouse"


def _wait_for_change(window, before: list[UiElement], timeout: float):
    """Return (changed, new names) as soon as the visible names differ."""
    old = {e.name for e in before}
    deadline = time.perf_counter() + timeout

    while True:
        names = list(dict.fromkeys(e.name for e in scan_window(window)))
        changed = set(names) != old
        if changed or time.perf_counter() >= deadline:
            return changed, [n for n in names if n not in old][:10]
        time.sleep(0.02)


def _wait_for_window(title: str, timeout: float = 3):
    """Find the window. An app that was just started may need a moment."""
    deadline = time.perf_counter() + timeout
    while True:
        window, error = find_window(title)
        if error != "window_not_found" or time.perf_counter() >= deadline:
            return window, error
        time.sleep(0.1)


def _clickable(elements: list[UiElement]) -> list[UiElement]:
    return [e for e in elements if e.type in CLICKABLE_TYPES]


def _rescan_if_sparse(window, elements: list[UiElement]) -> list[UiElement]:
    """Apps such as VS Code show their content only after a first scan."""
    if len(_clickable(elements)) >= 10:
        return elements
    time.sleep(0.7)
    return scan_window(window)


def _shares_no_names(elements: list[UiElement]) -> bool:
    """Some apps, such as Discord, draw everything without telling Windows."""
    return not _clickable(elements)


def _list(window_title: str, contains: str, limit: int) -> dict:
    window, error = _wait_for_window(window_title)
    if error:
        return {"success": False, "error": error}

    wanted = contains.strip().casefold()
    elements = _rescan_if_sparse(window, scan_window(window))
    if _shares_no_names(elements):
        return {"success": False, "error": "names_not_available"}
    found = [e for e in _clickable(elements) if wanted in e.name.casefold()]

    # The same name twice is one line for the model.
    names = {(e.name, e.type.removesuffix("Control"), e.enabled): None for e in found}
    return {
        "success": True,
        "window": window.Name,
        "elements": [
            {"name": name, "type": kind, "enabled": enabled}
            for name, kind, enabled in list(names)[:limit]
        ],
        "not_shown": max(0, len(names) - limit),
    }


def _click(window_title: str, name: str, change_timeout: float) -> dict:
    window, error = _wait_for_window(window_title)
    if error:
        return {"success": False, "error": error}

    before = scan_window(window)
    element, error = choose_target(before, name)
    if error == "element_not_found":
        before = _rescan_if_sparse(window, before)
        element, error = choose_target(before, name)
        if error and _shares_no_names(before):
            error = "names_not_available"
    if error:
        return {"success": False, "error": error}

    try:
        method = _press(window, element)
    except Exception as exc:
        return {"success": False, "error": f"press_failed: {exc}"}

    # The press may close the window, for example a "Close" button.
    try:
        changed, new = _wait_for_change(window, before, change_timeout)
    except Exception:
        changed, new = None, []

    return {
        "success": True,
        "name": element.name,
        "method": method,
        # False means no visible name changed, not that the press failed.
        "changed": changed,
        "new_elements": new,
    }


def list_clickable(window_title: str, contains: str = "", limit: int = 80) -> dict:
    """List the names Jarvis can press in one window."""
    with auto.UIAutomationInitializerInThread():
        return _list(window_title, contains, limit)


def click_element(window_title: str, name: str, change_timeout: float = 0.5) -> dict:
    """Press one uniquely named element and report what changed."""
    # Tools may run in a worker thread, where COM must be initialized first.
    # _click keeps every Windows object local, so all are released before exit.
    with auto.UIAutomationInitializerInThread():
        return _click(window_title, name, change_timeout)
