"""Turkish and English names of common Windows applications."""

# Every name in a group means the same application. The second value is the
# name of the running process, which is the same in every Windows language.
_APPS = [
    (("Hesap Makinesi", "Calculator", "Calc"), "CalculatorApp.exe"),
    (("Not Defteri", "Notepad"), "Notepad.exe"),
    (("Ayarlar", "Settings", "Windows Ayarları", "Windows Settings"), "SystemSettings.exe"),
    (("Dosya Gezgini", "File Explorer", "Windows Explorer", "Explorer"), "explorer.exe"),
    (("Denetim Masası", "Control Panel"), None),
    (("Görev Yöneticisi", "Task Manager"), "Taskmgr.exe"),
    (("Ekran Alıntısı Aracı", "Snipping Tool"), "SnippingTool.exe"),
    (("Medya Oynatıcı", "Media Player"), "Microsoft.Media.Player.exe"),
    (("Paint", "Microsoft Paint"), "mspaint.exe"),
    (("Fotoğraflar", "Photos", "Microsoft Photos"), None),
    (("Kamera", "Camera"), None),
    (("Takvim", "Calendar"), None),
    (("Saat", "Clock"), None),
    (("Hava Durumu", "Weather"), None),
    (("Haritalar", "Maps"), None),
    (("Ses Kaydedici", "Sound Recorder", "Voice Recorder"), None),
    (("Yapışkan Notlar", "Sticky Notes"), None),
    (("Karakter Eşlem", "Character Map"), "charmap.exe"),
    # Jarvis itself runs on cmd.exe, so it must not be closed by name.
    (("Komut İstemi", "Command Prompt"), None),
    (("Telefon Bağlantısı", "Phone Link"), None),
    (("Windows Güvenliği", "Windows Security"), None),
    (("Microsoft Store", "Mağaza", "Store"), "WinStore.App.exe"),
    (("Word", "Microsoft Word"), "WINWORD.EXE"),
    (("Excel", "Microsoft Excel"), "EXCEL.EXE"),
    (("PowerPoint", "Microsoft PowerPoint"), "POWERPNT.EXE"),
    (("Visual Studio Code", "VS Code", "VSCode"), "Code.exe"),
    (("Google Chrome", "Chrome"), "chrome.exe"),
    (("Microsoft Edge", "Edge"), "msedge.exe"),
]


def simplify(name: str) -> str:
    """Compare names without case, Turkish letters or extra spaces."""
    text = name.casefold().replace("\u0307", "")
    return " ".join(text.translate(str.maketrans("ıçğöşü", "icgosu")).split())


def _group(name: str):
    wanted = simplify(name)
    for names, process in _APPS:
        if wanted in map(simplify, names):
            return names, process
    return (), None


def all_names(name: str) -> list[str]:
    """Return the given name first, then its names in the other language."""
    names, _ = _group(name)
    others = [other for other in names if simplify(other) != simplify(name)]
    return [name, *others]


def process_name(name: str) -> str | None:
    return _group(name)[1]
