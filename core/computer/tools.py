"""Jarvis tools for this computer. Permissions are in core/flight/policy.py."""
from typing import Literal

from langchain_core.tools import tool
from pydantic import Field
from typing_extensions import Annotated, TypedDict


Percent = Annotated[int, Field(ge=0, le=100)]
Change = Annotated[int, Field(ge=-100, le=100)]
Theme = Literal["light", "dark"]
StatusPart = Literal[
    "processor_and_programs", "memory", "disks", "internet", "uptime", "date_and_time",
]
SettingsPage = Literal[
    "home", "sound", "display", "bluetooth", "network", "update", "apps", "default_apps",
    "startup_apps", "storage", "power", "background", "colors", "notifications", "privacy",
    "microphone", "camera", "date_time", "language", "mouse", "keyboard", "accounts", "about",
]


# Sound and media

@tool
def audio_read() -> dict:
    """Read the volume and mute state of the speaker, the microphone and every program with sound."""
    from core.computer.audio import read_volume

    return read_volume()


@tool
def audio_set_volume(
    level: Percent | None = None, change: Change | None = None, application: str = "",
) -> dict:
    """
    Set the volume in percent. Give level for an exact value, or change to raise (+) or
    lower (-) it. Use 10 when the user names no amount. Leave application empty for the
    whole computer, or name one program, such as "Spotify".
    """
    from core.computer.audio import set_volume

    return set_volume(level, change, application)


@tool
def audio_set_mute(muted: bool, target: str = "speaker") -> dict:
    """Mute or unmute "speaker", "microphone" or one program by its name."""
    from core.computer.audio import set_mute

    return set_mute(muted, target)


@tool
def media_now_playing() -> dict:
    """Read which song or video plays now, in which player."""
    from core.computer.media import now_playing

    return now_playing()


@tool
def media_control(action: Literal["play", "pause", "toggle", "next", "previous"]) -> dict:
    """Play, pause or skip in the player that is open now, such as Spotify or a browser."""
    from core.computer.media import control

    return control(action)


# Information

@tool
def computer_status(parts: list[StatusPart] | None = None) -> dict:
    """
    Read processor load, memory, disks, internet (cable or Wi-Fi with its name), uptime, the programs that use the most,
    or the date and time. Name only the parts you need. Without parts, all are read.
    """
    from core.computer.status import read_status

    return read_status(parts or [])


# Windows and settings

@tool
def window_list() -> list[dict]:
    """List the open windows with program and state. The front window comes first."""
    from core.computer.windows import list_windows

    return list_windows()


@tool
def window_change(name: str, action: Literal["focus", "minimize", "maximize", "restore"]) -> dict:
    """Bring an open window to the front, or minimize, maximize or restore it.
    The name is a part of the title or the program."""
    from core.computer.windows import change_window

    return change_window(name, action)


@tool
def window_side_by_side(left: str, right: str) -> dict:
    """Place two open windows next to each other, each on one half of the screen."""
    from core.computer.windows import place_side_by_side

    return place_side_by_side(left, right)


@tool
def screen_lock() -> dict:
    """Lock the screen. Programs keep running."""
    from core.computer.windows import lock_screen

    return lock_screen()


@tool
def theme_read() -> dict:
    """Read whether Windows uses the light or the dark theme."""
    from core.computer.windows import read_theme

    return read_theme()


@tool
def theme_set(applications: Theme, taskbar: Theme) -> dict:
    """Set the light or dark theme. Use the same value twice unless the user asks for a mix."""
    from core.computer.windows import set_theme

    return set_theme(applications, taskbar)


@tool
def settings_open(page: SettingsPage) -> dict:
    """Open one page of the Windows Settings application."""
    from core.computer.windows import open_settings

    return open_settings(page)


@tool
def clipboard_read() -> dict:
    """Read the copied text. Only when the user asks for the clipboard or for what they copied."""
    from core.computer.windows import read_clipboard

    return read_clipboard()


@tool
def clipboard_write(text: str) -> dict:
    """Put text on the clipboard. It replaces what the user copied before."""
    from core.computer.windows import write_clipboard

    return write_clipboard(text)


class Part(TypedDict):
    """One part of the picture and the box around it, from 0 to 100."""
    name: str
    joined_to: str
    left: float
    top: float
    right: float
    bottom: float


@tool
def window_draw(
    window: str,
    view: Literal["from the side", "from the front", "from above"],
    parts: list[Part],
    svg: str,
    place: Literal[
        "as given", "left half", "right half", "left third", "middle third", "right third",
        "top left corner", "top right corner",
    ] = "as given",
    area: list[int] | None = None,
) -> dict:
    """
    Draw one object with the mouse in an open drawing program, such as Paint. Select the
    pencil and the color first. The square canvas goes from 0 to 100 in both directions.

    Plan before you draw. Choose the view: animals and vehicles are drawn from the side, an
    animal stands on four legs with a horizontal body and its head at one end. Then list the
    parts with their boxes, every leg, ear and the tail on its own. Joined parts overlap a
    little. Head, body and legs need believable sizes. Ears, eyes, nose or trunk belong inside
    or at the edge of the head box, legs under the body, wheels on the road. Then write svg so
    that every shape fills the box of its part.

    svg is normal SVG markup with named attributes, for example
    <ellipse cx="50" cy="55" rx="20" ry="12"/><path d="M30 60 C25 65 25 75 20 78"/>
    It holds only path, ellipse, circle, rect, line, polyline and polygon, without the svg tag,
    fill, style, transform or groups. Order the elements from back to front. A closed shape
    (a path that ends with Z, ellipse, circle, rect, polygon) hides everything before it, like
    a paper cutout. An open path hides nothing. So let parts overlap where they join: first the
    far legs and the tail, then the body, near legs, head, ears and at last the face.

    Draw a recognizable picture as in a coloring book: smooth curves for living things, the
    typical features large and clear, few small details, and nothing the user did not ask for.

    Draw one object per call, for example first the dog and then the tree. With several objects
    give each its own place: the tool then fits the object into it, so nothing overlaps. Two
    neighbours take "left half" and "right half", a sun takes a corner. Use "as given" for a
    single object, or to add something at an exact position to an object drawn "as given".
    Leave area empty for Paint.
    """
    from core.computer.draw import draw

    # view and parts are not needed here. Filling them in makes the model plan the picture.
    return draw(window, svg, area, place)


@tool
def window_clear_drawing(window: str) -> dict:
    """
    Remove the whole drawing in an open drawing program and check that the canvas is empty.
    Use it before a new drawing that must replace the old one. Ctrl+Z brings the drawing back.
    """
    from core.computer.draw import clear

    return clear(window)


# Files

@tool
def file_search(name: str, folder: str = "") -> dict:
    """
    Find files and folders by a part of their name, newest first. Without a folder it
    searches Desktop, Documents, Downloads, Pictures, Music and Videos.
    """
    from core.computer.files import search

    return search(name, folder)


@tool
def file_open(path: str) -> dict:
    """Open a file or folder in its normal program. Use a full path, or "Desktop/notes.txt"."""
    from core.computer.files import open_path

    return open_path(path)


@tool
def folder_create(path: str) -> dict:
    """Create a folder, for example "Desktop/Fatura"."""
    from core.computer.files import create_folder

    return create_folder(path)


@tool
def file_move(source: str, folder: str) -> dict:
    """Move a file or folder into another existing folder. Nothing is overwritten."""
    from core.computer.files import move

    return move(source, folder)


@tool
def file_rename(path: str, new_name: str) -> dict:
    """Rename a file or folder. Keep the file ending, such as .pdf."""
    from core.computer.files import rename

    return rename(path, new_name)


@tool
def file_delete(path: str) -> dict:
    """Move a file or folder to the Recycle Bin, where the user can restore it."""
    from core.computer.files import recycle

    return recycle(path)


# Power and commands

@tool
def power_change(action: Literal["shutdown", "restart", "sleep", "sign_out"]) -> dict:
    """Shut down, restart or sleep the computer, or sign the user out."""
    from core.computer.power import change_power

    return change_power(action)


@tool
def powershell_run(command: str) -> dict:
    """
    Run a Windows PowerShell 5.1 command, only when no other tool can do the job.
    The user sees the command and must allow it every time. It stops after 60 seconds.
    """
    from core.computer.shell import run_powershell

    return run_powershell(command)


# Coding

@tool
async def coding_delegate(
    task: str, project: str, assistant: Literal["auto", "chatgpt", "claude"] = "auto",
) -> dict:
    """
    Give a larger coding task to ChatGPT or Claude, which writes the files itself. Never use
    it for a small program that you can write yourself. It can take many minutes.
    task: everything the user asked for, complete, in the user's language, because the other
    program sees nothing else.
    project: a short name for a new project or an earlier one made this way, or the full path
    of an existing folder. assistant: "auto" unless the user named one.
    """
    from core.computer.coding import delegate

    return await delegate(task, project, assistant)


COMPUTER_TOOLS = [
    audio_read, audio_set_volume, audio_set_mute, media_now_playing, media_control,
    computer_status,
    window_list, window_change, window_side_by_side, window_draw, window_clear_drawing, screen_lock, theme_read, theme_set,
    settings_open, clipboard_read, clipboard_write,
    file_search, file_open, folder_create, file_move, file_rename, file_delete,
    power_change, powershell_run, coding_delegate,
]
