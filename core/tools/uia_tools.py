"""Jarvis tools that control Windows apps by element name (UI Automation)."""
import re
import threading

from langchain_core.tools import tool


# Two tool calls must not press elements in the same window at once.
_UIA_LOCK = threading.Lock()
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")

MAX_STEPS = 10

FALLBACK_HINT = (
    "Check the names with desktop_list_elements. If the element is not listed, "
    "fall back to desktop_inspect_screen."
)

NO_NAMES_HINT = (
    "This application does not share its element names with Windows. Do not try names "
    "again in it. Use its own search shortcut, or desktop_inspect_screen."
)


def _hide_email(text: str) -> str:
    # Some windows, such as Settings, show the account address as an element.
    return _EMAIL.sub("[e-mail hidden]", text)


@tool
def desktop_list_elements(window_title: str, contains: str = "") -> dict:
    """
    List the clickable elements of one open Windows application by name.

    Much faster than desktop_inspect_screen. Use a part of the window title.
    Use contains to return only names that include this text.
    """
    from core.tools.uia_control import list_clickable

    with _UIA_LOCK:
        result = list_clickable(window_title, contains)

    for element in result.get("elements", []):
        element["name"] = _hide_email(element["name"])
    if result.get("error") == "names_not_available":
        result["hint"] = NO_NAMES_HINT
    return result


@tool
def desktop_click_elements(window_title: str, names: list[str], purpose: str) -> dict:
    """
    Press one or more named elements of an open Windows application, in order.

    Give all known steps in one call, for example ["Beş", "Artı", "Üç", "Eşittir"].
    Names must match exactly as shown by desktop_list_elements.
    Stops at the first step that fails. No screenshot or coordinates are needed.
    """
    from core.tools.uia_control import click_element

    if not 1 <= len(names) <= MAX_STEPS:
        return {"success": False, "error": f"names must have 1 to {MAX_STEPS} items"}

    steps = []
    with _UIA_LOCK:
        for name in names:
            result = click_element(window_title, name)
            if "new_elements" in result:
                result["new_elements"] = [
                    _hide_email(text) for text in result["new_elements"]
                ]
            steps.append({"name": name, **result})
            if not result["success"]:
                no_names = result.get("error") == "names_not_available"
                return {
                    "success": False, "steps": steps,
                    "hint": NO_NAMES_HINT if no_names else FALLBACK_HINT,
                }

    return {"success": True, "steps": steps}
