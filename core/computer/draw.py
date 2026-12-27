"""Draw lines with the mouse in a drawing program."""
import math
import time

from PIL import ImageChops, ImageFilter
import pyautogui
import uiautomation as auto
import win32api
import win32con
import win32gui

from core.computer.svg import outlines
from core.computer.windows import _bring_to_front, _find
from core.live.task import stopped_by_user
from core.tools.screen_capture import ScreenCapture


# Holding the button in another program, such as Explorer, could move files.
_PROGRAMS = ("mspaint", "paintdotnet", "krita", "gimp", "photoshop", "inkscape")
_STEP_PIXELS = 12
_STEP_SECONDS = 0.004
_MARGIN = 0.05
# Parts of the canvas as left, top, right, bottom. The corners never touch the others.
_PLACES = {
    "left half": (0, 0.3, 1 / 2, 1), "right half": (1 / 2, 0.3, 1, 1),
    "left third": (0, 0.3, 1 / 3, 1), "middle third": (1 / 3, 0.3, 2 / 3, 1), "right third": (2 / 3, 0.3, 1, 1),
    "top left corner": (0, 0, 0.25, 0.3), "top right corner": (0.75, 0, 1, 0.3),
}


def _canvas(handle: int) -> tuple[int, int, int, int] | None:
    """Paint tells Windows where its canvas is. Return only the visible part."""
    with auto.UIAutomationInitializerInThread():
        canvas = view = None
        for control, _ in auto.WalkControl(auto.ControlFromHandle(handle), maxDepth=8):
            if control.AutomationId == "scrollViewer":
                view = control.BoundingRectangle
            elif control.AutomationId == "image":
                canvas = control.BoundingRectangle
                break
        if canvas is None:
            return None
        parts = [canvas] + ([view] if view else [])
        return (max(r.left for r in parts), max(r.top for r in parts),
                min(r.right for r in parts), min(r.bottom for r in parts))


def _take_pencil(handle: int) -> None:
    """Select the pencil in Paint, unless a pencil, brush or eraser is already in use."""
    with auto.UIAutomationInitializerInThread():
        pencil = None
        for control, _ in auto.WalkControl(auto.ControlFromHandle(handle), maxDepth=12):
            if control.AutomationId in ("PencilTool", "EraserTool"):
                if control.GetPattern(auto.PatternId.TogglePattern).ToggleState:
                    return
                if control.AutomationId == "PencilTool":
                    pencil = control
            elif control.AutomationId == "BrushesSplitButton":
                if control.GetPattern(auto.PatternId.SelectionItemPattern).IsSelected:
                    return
                break
        if pencil:
            pencil.GetPattern(auto.PatternId.TogglePattern).Toggle()
            time.sleep(0.2)


def _to_screen(lines, area, place="as given") -> list[list[tuple[int, int]]]:
    """
    Turn points from 0 to 100 into screen points. They keep their position on a square in the
    middle, or the whole drawing is fitted into one place and stands on its lower edge.
    """
    left, top, right, bottom = area
    width, height = right - left, bottom - top
    margin = min(width, height) * _MARGIN
    if min(width, height) < 60:
        raise ValueError("The drawing area is too small.")
    if place == "as given":
        scale = (min(width, height) - 2 * margin) / 100
        x0, y0 = (left + right) / 2 - 50 * scale, (top + bottom) / 2 - 50 * scale
    else:
        a, b, c, d = _PLACES[place]
        xs, ys = zip(*(point for line in lines for point in line))
        wide, high = max(max(xs) - min(xs), 1), max(max(ys) - min(ys), 1)
        scale = min(((c - a) * width - 2 * margin) / wide, ((d - b) * height - 2 * margin) / high)
        x0 = left + (a + c) / 2 * width - (min(xs) + max(xs)) / 2 * scale
        y0 = top + d * height - margin - max(ys) * scale
    return [[(round(x0 + x * scale), round(y0 + y * scale)) for x, y in line] for line in lines]


def _check(handle: int) -> None:
    if win32api.GetCursorPos() == (0, 0):
        raise pyautogui.FailSafeException("The user moved the mouse to the corner.")
    if stopped_by_user():
        raise RuntimeError("The user stopped the drawing. Some lines are already there.")
    if win32gui.GetForegroundWindow() != handle:
        raise RuntimeError("Another window came to the front, so the drawing stopped. Some lines are already there.")


def _move(x: int, y: int) -> None:
    """Send a real mouse movement. Paint ignores a pointer that only jumps."""
    left, top = win32api.GetSystemMetrics(win32con.SM_XVIRTUALSCREEN), win32api.GetSystemMetrics(win32con.SM_YVIRTUALSCREEN)
    width, height = win32api.GetSystemMetrics(win32con.SM_CXVIRTUALSCREEN), win32api.GetSystemMetrics(win32con.SM_CYVIRTUALSCREEN)
    win32api.mouse_event(
        win32con.MOUSEEVENTF_MOVE | win32con.MOUSEEVENTF_ABSOLUTE | win32con.MOUSEEVENTF_VIRTUALDESK,
        math.ceil((x - left) * 65536 / width), math.ceil((y - top) * 65536 / height),
    )


def _drawn_share(before, after, shapes, origin) -> float:
    """Return how much of the wanted lines really appeared, from 0 to 1."""
    # A changed pixel up to 4 pixels away still belongs to the line
    changed = ImageChops.difference(before, after).convert("L").point(lambda v: 255 if v > 8 else 0)
    changed = changed.filter(ImageFilter.MaxFilter(9))
    hits = []
    for shape in shapes:
        for (x, y), (x2, y2) in zip(shape, shape[1:]):
            for part in (0.25, 0.5, 0.75):
                point = (round(x + (x2 - x) * part) - origin[0], round(y + (y2 - y) * part) - origin[1])
                hits.append(changed.getpixel(point) > 0)
    return sum(hits) / len(hits)


def _draw_line(handle: int, points: list[tuple[int, int]]) -> None:
    _check(handle)
    _move(*points[0])
    time.sleep(0.03)
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
    try:
        for (x, y), (x2, y2) in zip(points, points[1:]):
            steps = max(1, round(math.dist((x, y), (x2, y2)) / _STEP_PIXELS))
            for step in range(1, steps + 1):
                _check(handle)
                _move(round(x + (x2 - x) * step / steps), round(y + (y2 - y) * step / steps))
                time.sleep(_STEP_SECONDS)
        time.sleep(0.02)
    finally:
        # Never leave the button pressed, whatever happened
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)
    time.sleep(0.02)


def _open(name: str) -> dict:
    window = _find(name)
    if not window["program"].startswith(_PROGRAMS):
        raise PermissionError(f"Drawing works only in a drawing program, not in {window['program']}.")
    if not _bring_to_front(window["handle"]):
        raise RuntimeError("The drawing window could not be brought to the front.")
    return window


def clear(name: str) -> dict:
    """Empty the canvas and look whether it is really empty."""
    window = _open(name)
    handle = window["handle"]
    canvas = _canvas(handle)
    if canvas is None:
        raise ValueError("This program does not tell where its canvas is, so it cannot be cleared safely.")
    for keys in (("esc",), ("ctrl", "a"), ("delete",)):
        _check(handle)
        pyautogui.hotkey(*keys)
        time.sleep(0.3)
    mouse = win32api.GetCursorPos()
    _move(canvas[0], win32gui.GetWindowRect(handle)[1] + 5)
    time.sleep(0.2)
    # The edge of the canvas can show handles and shadows
    picture = ScreenCapture().capture_region(
        canvas[0] + 10, canvas[1] + 10, canvas[2] - canvas[0] - 20, canvas[3] - canvas[1] - 20)
    win32api.SetCursorPos(mouse)
    empty = all(high - low <= 8 for low, high in picture.convert("RGB").getextrema())
    result = {"success": empty, "window": window["title"]}
    if not empty:
        result["error"] = "The canvas is not empty. A message of the program may be open. Do not draw over it."
    return result


def draw(name: str, svg: str, area=None, place="as given") -> dict:
    lines = outlines(svg)
    window = _open(name)
    handle = window["handle"]
    found = _canvas(handle)
    if found is None and not area:
        raise ValueError(
            "This program does not tell where its canvas is. Find it with "
            "desktop_inspect_screen and give area as [left, top, right, bottom]."
        )
    canvas = found or tuple(area)
    frame = win32gui.GetWindowRect(handle)
    if len(canvas) != 4 or canvas[0] < frame[0] or canvas[1] < frame[1] or canvas[2] > frame[2] or canvas[3] > frame[3]:
        raise ValueError("The area must be inside the drawing window.")

    shapes = _to_screen(lines, canvas, place)
    _take_pencil(handle)
    region = (canvas[0], canvas[1], canvas[2] - canvas[0], canvas[3] - canvas[1])
    mouse = win32api.GetCursorPos()
    # The pointer itself must not count as a drawn line
    _move(canvas[0], frame[1] + 5)
    time.sleep(0.15)
    before = ScreenCapture().capture_region(*region)
    for shape in shapes:
        _draw_line(handle, shape)
    _move(canvas[0], frame[1] + 5)
    time.sleep(0.2)
    share = _drawn_share(before, ScreenCapture().capture_region(*region), shapes, canvas[:2])
    win32api.SetCursorPos(mouse)

    result = {
        "success": share >= 0.9, "window": window["title"],
        "lines_sent": len(shapes), "drawn_percent": round(100 * share),
    }
    if share == 0:
        result["error"] = "Nothing appeared on the canvas. Select a pencil or brush and a visible color first."
    elif share < 0.9:
        result["error"] = (
            "Only a part of the drawing was seen. Lines drawn over older ones are not counted. "
            "Look once with desktop_inspect_screen before you say that it is done."
        )
    return result
