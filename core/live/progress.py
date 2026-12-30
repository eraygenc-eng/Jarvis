"""Describe tool calls in short sentences, without asking the model.

Typed text is never shown, because it can be private.
"""
import re
from urllib.parse import urlsplit

from core.research.source_planner import SOURCE_DOMAINS
from core.research.task_classifier import normalize_text


# The first match wins, so return dates come before departure dates.
_FIELDS = (
    (r"cookie|consent|cerez", "çerez penceresini kapatıyorum"),
    (r"return date|donus tarih", "dönüş tarihini seçiyorum"),
    (r"check.?out|cikis tarih", "çıkış tarihini seçiyorum"),
    (r"check.?in|giris tarih", "giriş tarihini seçiyorum"),
    (r"date|tarih|calendar|takvim", "tarihleri seçiyorum"),
    (r"nereden|origin|departure|kalkis", "kalkış yerini seçiyorum"),
    (r"nereye|destination|arrival|varis", "varış yerini seçiyorum"),
    (r"passenger|yolcu|adult|yetiskin|guest|misafir", "kişi sayısını ayarlıyorum"),
    (r"search button|submit|(?:ucus|bilet|otel) (?:ara|bul)\b|\bara (?:dugme|buton)", "aramayı başlatıyorum"),
    (r"filter|filtre|sort|sirala", "sonuçları süzüyorum"),
)

_TOOLS = {
    "browser_snapshot": "sayfadaki bilgileri okuyorum",
    "browser_find": "sayfadaki bilgileri okuyorum",
    "browser_wait_for": "sayfanın yüklenmesini bekliyorum",
    "browser_type": "bilgileri giriyorum",
    "browser_fill_form": "bilgileri giriyorum",
    "ucuzabilet_go_to_month": "tarihleri seçiyorum",
    "ucuzabilet_set_adults": "kişi sayısını ayarlıyorum",
    "ucuzabilet_select_airport": "havalimanlarını seçiyorum",
    "web_search": "internette arıyorum",
    "web_search_tool": "internette arıyorum",
    "desktop_inspect_screen": "ekrana bakıyorum",
    "desktop_list_elements": "ekrana bakıyorum",
    "research_add_result": "bulduğum teklifi kaydediyorum",
    "research_verify_product": "fiyatı doğruluyorum",
    "research_rankings": "sonuçları karşılaştırıyorum",
    "research_finalize": "sonuçları karşılaştırıyorum",
    "audio_read": "ses seviyesine bakıyorum",
    "audio_set_volume": "sesi ayarlıyorum",
    "audio_set_mute": "sesi ayarlıyorum",
    "media_now_playing": "çalan parçaya bakıyorum",
    "media_control": "oynatıcıyı kontrol ediyorum",
    "computer_status": "bilgisayarın durumuna bakıyorum",
    "window_list": "açık pencerelere bakıyorum",
    "window_change": "pencereyi ayarlıyorum",
    "window_side_by_side": "pencereleri yan yana diziyorum",
    "window_draw": "çizim yapıyorum",
    "window_clear_drawing": "çizimi siliyorum",
    "screen_lock": "ekranı kilitliyorum",
    "theme_read": "temaya bakıyorum",
    "theme_set": "temayı değiştiriyorum",
    "settings_open": "Windows ayarlarını açıyorum",
    "clipboard_read": "panoyu okuyorum",
    "clipboard_write": "panoya kopyalıyorum",
    "file_search": "dosyalarda arıyorum",
    "file_open": "dosyayı açıyorum",
    "folder_create": "klasörü oluşturuyorum",
    "file_move": "dosyayı taşıyorum",
    "file_rename": "dosyanın adını değiştiriyorum",
    "file_delete": "dosyayı Geri Dönüşüm Kutusu'na gönderiyorum",
    "power_change": "bilgisayarın güç durumunu değiştiriyorum",
    "powershell_run": "PowerShell komutunu çalıştırıyorum",
    "coding_delegate": "kod işini devrediyorum",
}

# Stopping during these leaves nothing behind.
_READ_ONLY = {
    "browser_snapshot", "browser_find", "browser_wait_for", "browser_take_screenshot",
    "browser_network_requests", "browser_console_messages", "calculator",
    "desktop_inspect_screen", "desktop_list_elements", "desktop_get_screen_size",
    "desktop_get_mouse_position", "web_search", "web_search_tool",
    "audio_read", "media_now_playing", "computer_status", "window_list",
    "theme_read", "clipboard_read", "file_search",
}


def site_name(url: str) -> str:
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").removeprefix("www.")
    except ValueError:
        return "Sayfa"
    if host in {"google.com", "google.com.tr"}:
        if parts.path.startswith("/travel/flights"):
            return "Google Flights"
        return "Google Hotels" if parts.path.startswith("/travel") else "Google"
    for name, domains in SOURCE_DOMAINS.items():
        if any(host == domain or host.endswith("." + domain) for domain in domains):
            return name
    return host or "Sayfa"


def describe(tool: str, arguments: dict) -> str | None:
    """Return what the tool does now, or None when it is not worth a message."""
    if tool == "browser_navigate":
        return f"{site_name(str(arguments.get('url', '')))} sayfasını açıyorum"
    if tool in {"open_application", "launch_game", "close_application"}:
        name = next((v for v in arguments.values() if isinstance(v, str) and v), "uygulama")
        return f"{name} {'kapatıyorum' if tool.startswith('close') else 'açıyorum'}"
    if tool in {"browser_click", "browser_type"}:
        label = normalize_text(str(arguments.get("element", ""))).replace("\u0307", "")
        for pattern, message in _FIELDS:
            if re.search(pattern, label):
                return message
    if tool.startswith("desktop_") and tool not in _TOOLS and tool not in _READ_ONLY:
        return "ekranda işlem yapıyorum"
    return _TOOLS.get(tool)


def changes_something(tool: str) -> bool:
    return tool not in _READ_ONLY and not tool.startswith("research_")


def describe_result(tool: str, arguments: dict, result) -> str | None:
    failed = getattr(result, "status", None) == "error"
    content = getattr(result, "content", "")
    text = content if isinstance(content, str) else " ".join(
        str(block.get("text", "")) for block in content if isinstance(block, dict)
    )
    if tool == "browser_navigate" and "NAVIGATION SKIPPED" not in text:
        name = site_name(str(arguments.get("url", "")))
        return f"{name} açılmadı, başka bir yol deniyorum." if failed else f"{name} açıldı."
    if tool == "research_start_source" and text.startswith("SOURCE RESEARCH STARTED"):
        return f"Sıradaki site: {arguments.get('source')}."
    return None
