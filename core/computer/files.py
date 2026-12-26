"""Search, open, create, move, rename and recycle files.

Files that hold passwords or keys are never listed, opened or changed.
"""
from datetime import datetime
import os
from pathlib import Path
import re
import shutil
import time

import pythoncom
import win32con
import win32file
from win32com.shell import shell, shellcon

from core.tools.app_names import simplify


PROJECT = Path(__file__).resolve().parents[2]
SEARCH_SECONDS = 8
MAX_RESULTS = 20

_DOWNLOADS = pythoncom.MakeIID("{374DE290-123F-4565-9164-39C4925E467B}")
_KNOWN_FOLDERS = {
    "desktop": (shellcon.CSIDL_DESKTOPDIRECTORY, ("masaustu",)),
    "documents": (shellcon.CSIDL_PERSONAL, ("belgeler", "belgelerim")),
    "downloads": (None, ("indirilenler",)),
    "pictures": (shellcon.CSIDL_MYPICTURES, ("resimler",)),
    "music": (shellcon.CSIDL_MYMUSIC, ("muzik",)),
    "videos": (shellcon.CSIDL_MYVIDEO, ("videolar",)),
}

_SECRET_SUFFIXES = {
    ".env", ".kdbx", ".kdb", ".key", ".pem", ".pfx", ".p12", ".ppk", ".jks", ".keystore",
    ".gpg", ".asc", ".ovpn", ".rdp", ".1pux", ".wallet",
}
_SECRET_NAMES = re.compile(
    r"^\.env|^id_(?:rsa|dsa|ecdsa|ed25519)|passw|parola|sifre|credential|secret|"
    r"^\.?(?:netrc|pgpass|git-credentials|npmrc|pypirc)$|^login data|^cookies$|^wallet\.dat$|"
    r"(?:^|[^a-z])(?:api|private)[ _-]?keys?(?:[^a-z]|$)|(?:access|auth)[ _-]?tokens?(?:[^a-z]|$)"
)
_SECRET_FOLDERS = {".ssh", ".aws", ".azure", ".gnupg", ".kube", ".docker"}

# Opening one of these runs a program or changes the system
PROGRAM_SUFFIXES = {
    ".exe", ".com", ".scr", ".pif", ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".js",
    ".jse", ".wsf", ".wsh", ".hta", ".msi", ".msix", ".msixbundle", ".appx", ".appxbundle",
    ".appinstaller", ".msp", ".reg", ".jar", ".py", ".pyw", ".cpl", ".msc", ".lnk", ".url",
    ".chm", ".application", ".appref-ms", ".inf", ".library-ms", ".settingcontent-ms",
    ".iso", ".img", ".vhd", ".vhdx",
}

_SKIPPED_FOLDERS = {
    "node_modules", "__pycache__", "appdata", "$recycle.bin", "system volume information",
    "windows", "program files", "program files (x86)", "programdata",
}


def _clean_name(name: str) -> str:
    # Windows ignores dots and spaces at the end of a name
    return name.rstrip(". ")


def is_secret(path: Path) -> bool:
    name = simplify(_clean_name(path.name))
    folders = {simplify(part) for part in path.parts}
    return bool(
        folders & _SECRET_FOLDERS
        or Path(name).suffix in _SECRET_SUFFIXES
        or _SECRET_NAMES.search(name)
    )


def known_folder(name: str) -> Path | None:
    wanted = simplify(name)
    for key, (number, others) in _KNOWN_FOLDERS.items():
        if wanted == key or wanted in others:
            if number is None:
                return Path(shell.SHGetKnownFolderPath(_DOWNLOADS, 0, 0))
            return Path(shell.SHGetFolderPath(0, number, None, 0))
    return None


def resolve(text: str) -> Path:
    """Read a full path, or one that starts with a known folder: "Desktop/notes.txt"."""
    value = text.strip().strip('"')
    parts = re.split(r"[\\/]+", value)
    folder = known_folder(parts[0])
    path = folder.joinpath(*parts[1:]) if folder else Path(value)
    # A colon after the drive letter would mean a hidden second stream of the file
    if (
        not value or not path.is_absolute() or ".." in path.parts
        or value.startswith(("\\\\", "//")) or ":" in str(path)[2:]
    ):
        raise ValueError(
            "Give a full path on this computer, or start with Desktop, Documents, "
            "Downloads, Pictures, Music or Videos."
        )
    return path


def _allowed(path: Path) -> Path:
    # A link must not lead to a hidden secret file
    if is_secret(path) or is_secret(path.resolve()):
        raise PermissionError("This file may hold passwords or keys. Jarvis never touches such files.")
    return path


def _existing(text: str) -> Path:
    path = _allowed(resolve(text))
    if not path.exists():
        raise FileNotFoundError(f"Not found: {path}")
    return path


def _in_system_folder(path: Path) -> bool:
    names = ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData")
    folders = [Path(os.environ[name]).resolve() for name in names if os.environ.get(name)]
    real = path.resolve()
    return any(real == folder or folder in real.parents for folder in folders)


def _changeable(path: Path) -> Path:
    """Refuse anything that Windows, the user profile or Jarvis needs."""
    real = path.resolve()
    kept = [
        Path.home().resolve(), Path.home().resolve() / "AppData", PROJECT,
        *(known_folder(name).resolve() for name in _KNOWN_FOLDERS),
    ]
    if (
        real == Path(real.anchor)
        or any(real == folder or real in folder.parents for folder in kept)
        or _in_system_folder(path)
    ):
        raise PermissionError(f"This folder is protected: {path}")
    return path


def _describe(path: Path) -> dict:
    info = path.stat()
    folder = path.is_dir()
    return {
        "path": str(path), "type": "folder" if folder else "file",
        "size_kb": None if folder else round(info.st_size / 1024, 1),
        "modified": f"{datetime.fromtimestamp(info.st_mtime):%Y-%m-%d %H:%M}",
    }


def search(name: str, folder: str = "") -> dict:
    """Find names that contain every word. Without a folder, search the user's folders."""
    words = simplify(name.replace("*", " ")).split()
    if not words:
        raise ValueError("Give a part of the file name.")
    if folder:
        roots = [_existing(folder)]
    else:
        roots = list(dict.fromkeys(known_folder(key) for key in _KNOWN_FOLDERS))

    deadline = time.monotonic() + SEARCH_SECONDS
    results, complete = [], True
    for root in roots:
        for current, folders, files in os.walk(root):
            if time.monotonic() > deadline:
                complete = False
                break
            folders[:] = [
                f for f in folders
                if not f.startswith(".") and f.casefold() not in _SKIPPED_FOLDERS
            ]
            for entry in (*folders, *files):
                path = Path(current, entry)
                if all(word in simplify(entry) for word in words) and not is_secret(path):
                    try:
                        results.append(_describe(path))
                    except OSError:
                        continue

    results.sort(key=lambda item: item["modified"], reverse=True)
    return {
        "found": len(results), "results": results[:MAX_RESULTS],
        # False means that the time ran out before every folder was read
        "complete": complete, "searched": [str(root) for root in roots],
    }


def starts_program(text: str) -> bool:
    """True when opening the path could run something, also when that is unknown."""
    try:
        path = resolve(text)
        names = (path.name, path.resolve().name)
    except (ValueError, OSError):
        return True
    return any(Path(_clean_name(name)).suffix.casefold() in PROGRAM_SUFFIXES for name in names)


def open_path(text: str) -> dict:
    path = _existing(text)
    os.startfile(path)
    return {"success": True, "opened": str(path)}


def create_folder(text: str) -> dict:
    path = _allowed(resolve(text))
    if _in_system_folder(path):
        raise PermissionError(f"This folder is protected: {path.parent}")
    path.mkdir(parents=True)
    return {"success": True, "created": str(path)}


def _new_place(path: Path) -> Path:
    _changeable(_allowed(path))
    if path.exists():
        raise FileExistsError(f"Something with this name is already there: {path}")
    return path


def move(source: str, folder: str) -> dict:
    path = _changeable(_existing(source))
    target = _existing(folder)
    if not target.is_dir():
        raise NotADirectoryError(f"Not a folder: {target}")
    if path.resolve() in (target.resolve(), *target.resolve().parents):
        raise ValueError("A folder cannot be moved into itself.")
    new = _new_place(target / path.name)
    shutil.move(path, new)
    return {"success": True, "from": str(path), "to": str(new)}


def rename(source: str, new_name: str) -> dict:
    path = _changeable(_existing(source))
    name = new_name.strip()
    if not name or re.search(r'[\\/:*?"<>|\x00-\x1f]', name) or name.endswith("."):
        raise ValueError("The new name must be a plain name without a folder.")
    new = path.with_name(name)
    # "a.txt" to "A.txt" is the same file for Windows
    if not (new.exists() and new.samefile(path)):
        _new_place(new)
    path.rename(new)
    return {"success": True, "from": str(path), "to": str(new)}


def recycle(source: str) -> dict:
    """Move a file or folder to the Recycle Bin. Never delete it for good."""
    path = _changeable(_existing(source))
    if win32file.GetDriveType(path.resolve().anchor) != win32con.DRIVE_FIXED:
        raise PermissionError("This drive has no Recycle Bin, so the file would be lost. It was not deleted.")

    pythoncom.CoInitialize()
    try:
        # Windows itself asks when something is too big for the Recycle Bin
        code, stopped = shell.SHFileOperation((
            0, shellcon.FO_DELETE, str(path), None,
            shellcon.FOF_ALLOWUNDO | shellcon.FOF_NOCONFIRMATION | shellcon.FOF_NOERRORUI
            | shellcon.FOF_SILENT | shellcon.FOF_WANTNUKEWARNING, None, None,
        ))
    finally:
        pythoncom.CoUninitialize()
    if code or stopped or path.exists():
        raise OSError(f"Windows did not delete it (code {code}): {path}")
    return {"success": True, "moved_to_recycle_bin": str(path)}
