import re
import ipaddress
import unicodedata

from urllib.parse import urlparse
from dataclasses import dataclass
from enum import Enum
from typing import Any


class SecurityAction(str, Enum):
    ALLOW = "allow"
    CONFIRM = "confirm"
    BLOCK = "block"


class ToolPermission(str, Enum):
    ALLOW = "allow"
    CONDITIONAL = "conditional"
    CONFIRM = "confirm"
    BLOCK = "block"


@dataclass
class SecurityDecision:
    action: SecurityAction
    reason: str


# Define the default permission for each tool
TOOL_PERMISSIONS = {
    # Safe tools
    "calculator": ToolPermission.ALLOW,
    "web_search": ToolPermission.ALLOW,

    "research_status": ToolPermission.ALLOW,
    "research_mark_source_checked": ToolPermission.ALLOW,
    "research_add_result": ToolPermission.ALLOW,

    "browser_close": ToolPermission.ALLOW,
    "browser_resize": ToolPermission.ALLOW,
    "browser_console_messages": ToolPermission.ALLOW,
    "browser_find": ToolPermission.ALLOW,
    "browser_navigate_back": ToolPermission.ALLOW,
    "browser_network_requests": ToolPermission.ALLOW,
    "browser_network_request": ToolPermission.ALLOW,
    "browser_take_screenshot": ToolPermission.ALLOW,
    "browser_snapshot": ToolPermission.ALLOW,
    "browser_hover": ToolPermission.ALLOW,
    "browser_wait_for": ToolPermission.ALLOW,

    "open_application": ToolPermission.ALLOW,
    # A normal close lets the program ask about unsaved work
    "close_application": ToolPermission.CONDITIONAL,

    "desktop_get_screen_size": ToolPermission.ALLOW,
    "desktop_get_mouse_position": ToolPermission.ALLOW,
    "desktop_move_mouse": ToolPermission.ALLOW,
    "desktop_scroll": ToolPermission.ALLOW,
    
    # Safe research verification tools
    "research_verify_result": ToolPermission.ALLOW,
    "research_verify_product": ToolPermission.ALLOW,
    "research_finalize": ToolPermission.ALLOW,
    "research_start_source": ToolPermission.ALLOW,
    "research_complete_source": ToolPermission.ALLOW,
    "research_rankings": ToolPermission.ALLOW,
    "research_finish_without_winner": ToolPermission.ALLOW,
    "research_confirm_final_page": ToolPermission.ALLOW,
    "research_set_offer_url": ToolPermission.ALLOW,
    "research_confirm_staging_page": ToolPermission.ALLOW,
    "research_mark_staging_blocked": ToolPermission.ALLOW,
    "research_record_discovery_attempt": ToolPermission.ALLOW,
    "research_block_verification": ToolPermission.ALLOW,
    "research_read_observation": ToolPermission.ALLOW,

    # Safe desktop perception tools
    "desktop_inspect_screen": ToolPermission.ALLOW,
    "desktop_list_elements": ToolPermission.ALLOW,
    "desktop_get_screen_size": ToolPermission.ALLOW,
    "desktop_get_mouse_position": ToolPermission.ALLOW,
    "desktop_move_mouse": ToolPermission.ALLOW,
    "desktop_scroll": ToolPermission.ALLOW,


    "ucuzabilet_go_to_month": ToolPermission.ALLOW,
    "ucuzabilet_set_adults": ToolPermission.ALLOW,
    "ucuzabilet_select_airport": ToolPermission.ALLOW,


    # Tools that need extra checks
    "browser_navigate": ToolPermission.CONDITIONAL,
    "browser_click": ToolPermission.CONDITIONAL,
    "browser_fill_form": ToolPermission.CONDITIONAL,
    "browser_press_key": ToolPermission.CONDITIONAL,
    "browser_type": ToolPermission.CONDITIONAL,
    "browser_drag": ToolPermission.CONDITIONAL,
    "browser_select_option": ToolPermission.CONDITIONAL,
    "browser_tabs": ToolPermission.CONDITIONAL,
    "browser_handle_dialog": ToolPermission.CONDITIONAL,
    "browser_evaluate": ToolPermission.CONDITIONAL,


    "desktop_click_mouse": ToolPermission.CONDITIONAL,
    "desktop_double_click": ToolPermission.CONDITIONAL,
    "desktop_right_click": ToolPermission.CONDITIONAL,
    "desktop_type_text": ToolPermission.CONDITIONAL,
    "desktop_press_key": ToolPermission.CONDITIONAL,
    "desktop_hotkey": ToolPermission.CONDITIONAL,

    # Desktop actions need contextual security checks
    "desktop_click_mouse": ToolPermission.CONDITIONAL,
    "desktop_double_click": ToolPermission.CONDITIONAL,
    "desktop_right_click": ToolPermission.CONDITIONAL,
    "desktop_type_text": ToolPermission.CONDITIONAL,
    "desktop_press_key": ToolPermission.CONDITIONAL,
    "desktop_hotkey": ToolPermission.CONDITIONAL,



    # Checks the real names of the elements, not only the stated purpose
    "desktop_click_elements": ToolPermission.CONDITIONAL,

    # Tools that always need user confirmation
    
    "launch_game": ToolPermission.CONFIRM,
    "browser_file_upload": ToolPermission.CONFIRM,
    "browser_drop": ToolPermission.CONFIRM,


    # Tools for this computer (core/computer). Reading, sound, windows and
    # settings are easy to undo. clipboard_read is also checked in its middleware.
    "audio_read": ToolPermission.ALLOW,
    "audio_set_volume": ToolPermission.ALLOW,
    "audio_set_mute": ToolPermission.ALLOW,
    "media_now_playing": ToolPermission.ALLOW,
    "media_control": ToolPermission.ALLOW,
    "computer_status": ToolPermission.ALLOW,
    "window_list": ToolPermission.ALLOW,
    "window_change": ToolPermission.ALLOW,
    "window_side_by_side": ToolPermission.ALLOW,
    # Works only in drawing programs, see core/computer/draw.py
    "window_draw": ToolPermission.ALLOW,
    "window_clear_drawing": ToolPermission.ALLOW,
    "screen_lock": ToolPermission.ALLOW,
    "theme_read": ToolPermission.ALLOW,
    "theme_set": ToolPermission.ALLOW,
    "settings_open": ToolPermission.ALLOW,
    "clipboard_read": ToolPermission.ALLOW,
    "clipboard_write": ToolPermission.ALLOW,
    "file_search": ToolPermission.ALLOW,
    "folder_create": ToolPermission.ALLOW,
    "file_open": ToolPermission.CONDITIONAL,
    "file_move": ToolPermission.CONFIRM,
    "file_rename": ToolPermission.CONFIRM,
    "file_delete": ToolPermission.CONFIRM,
    "power_change": ToolPermission.CONFIRM,
    "powershell_run": ToolPermission.CONFIRM,
    # Sends the task to another company's program, which then changes files
    "coding_delegate": ToolPermission.CONFIRM,

    # Tools that are always blocked
    "browser_run_code_unsafe": ToolPermission.BLOCK,
}


# Actions that may create an external or irreversible effect
SENSITIVE_ACTION_KEYWORDS = {
    # Purchase and payment
    "purchase",
    "buy now",
    "place order",
    "confirm order",
    "complete order",
    "complete purchase",
    "payment",
    "pay now",
    "confirm payment",

    # Booking and reservation
    "book now",
    "confirm booking",
    "complete booking",
    "reserve now",
    "confirm reservation",

    # Turkish purchase and payment
    "satın al",
    "satin al",
    "sipariş ver",
    "siparis ver",
    "siparişi tamamla",
    "siparisi tamamla",
    "ödemeye geç",
    "odemeye gec",
    "ödeme yap",
    "odeme yap",
    "öde",
    "ode",

    # Turkish booking and reservation
    "rezervasyon yap",
    "rezervasyonu tamamla",
    "rezervasyonu onayla",
    "bilet al",

    # Messaging and publishing
    "send",
    "publish",
    "gönder",
    "gonder",
    "yayınla",
    "yayinla",

    # Destructive account actions
    "delete",
    "remove",
    "cancel",
    "unsubscribe",
    "sil",
    "iptal",

    # Authentication and credentials
    "login",
    "sign in",
    "change password",
    "giriş yap",
    "giris yap",
    "şifre değiştir",
    "sifre degistir",

    # Payment credentials
    "credit card",
    "debit card",
    "card number",
    "cvv",
    "cvc",
    "iban",
    "kart numarası",
    "kart numarasi",
    "son kullanma tarihi",
}


# Endings that a Turkish verb can take: silmek, sildim, siliniyor, silecek.
_VERB_ENDING = (
    r"(?:(?:[iu]?n|[iu]?l|t|tir)?(?:m[ae]\w*|[iu]?yor\w*|y?[ae]c[ae][kg]\w*|"
    r"y?[iu]p|y?[iu]n(?:[iu]z)?|s[iu]n\w*|d[iu]\w*|t[iu]\w*|"
    r"y?[ae]l[iu]m|y?[ae]y[iu]m|[aeiu]r))?"
)

# The model describes its actions in full sentences, so the plain keywords
# above are not enough. Patterns are matched against normalized text.
SENSITIVE_ACTION_PATTERNS = tuple(
    re.compile(rf"(?<!\w)(?:{pattern})(?!\w)")
    for pattern in (
        # Turkish verbs
        rf"(?!silindir)sil{_VERB_ENDING}",
        rf"(?:gonder|yayinla|yayimla|paylas){_VERB_ENDING}",
        r"iptal\w*",
        r"ode(?:mek\w*|yip|yecek\w*|niyor\w*|necek\w*|yin|yiniz|yelim|yeyim)",
        r"(?:siparis|rezervasyon|odeme|satin alma)\w*\s+(?:\w+\s+)?"
        rf"(?:onayla|tamamla|bitir|gerceklestir|yap|ver|gec){_VERB_ENDING}",
        rf"hesa[bp]\w*\s+(?:\w+\s+)?(?:kapat|kaldir|dondur){_VERB_ENDING}",

        # English verbs
        r"delet(?:e[sd]?|ing)",
        r"remov(?:e[sd]?|ing)",
        r"cancel(?:s|l?ed|l?ing)?",
        r"send(?:s|ing)?",
        r"publish(?:es|ed|ing)?",
        r"purchas(?:e[sd]?|ing)",
        r"unsubscrib(?:e[sd]?|ing)",
        r"buying|paying",
        r"(?:plac|confirm|complet|submit|finaliz)\w*\s+(?:\w+\s+)?"
        r"(?:order|purchase|payment|booking|reservation)s?",
    )
)

# Removing something in a Windows application is often permanent. On websites
# these words mostly belong to harmless filters, so they are checked separately.
SENSITIVE_DESKTOP_PATTERNS = tuple(
    re.compile(rf"(?<!\w)(?:{pattern})(?!\w)")
    for pattern in (
        rf"(?:kaldir|sifirla|bosalt|bicimlendir|formatla){_VERB_ENDING}",
        r"uninstall(?:s|ed|ing)?",
        r"format(?:ting)?\s+(?:the\s+)?(?:disk|drive)",
    )
)

# Commands that destroy data or stop the system when typed into a terminal
DESTRUCTIVE_COMMAND = re.compile(
    r"(?:^|[\n;&|]|\bsudo\s)\s*(?:"
    r"(?:del|erase|rmdir|rd|rm|remove-item|ri)\s+\S|"
    r"format\s+[a-z]:|format-volume|diskpart|shutdown\b|"
    r"restart-computer|stop-computer|taskkill\b|stop-process\b|"
    r"reg\s+delete\b|git\s+(?:push|reset\s+--hard|clean)\b)",
    re.IGNORECASE,
)


def normalize_action_text(value: Any) -> str:
    """Lowercase text and replace Turkish letters, so "SİL" equals "sil"."""
    text = unicodedata.normalize("NFKD", str(value).casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))

    # Printed arguments show a line break as two characters.
    return re.sub(r"\\[nrt]", " ", text).replace("ı", "i")


def contains_sensitive_action(
    arguments: Any,
) -> str | None:
    # Convert tool arguments into searchable text
    arguments_text = normalize_action_text(arguments)

    for keyword in SENSITIVE_ACTION_KEYWORDS:
        normalized_keyword = normalize_action_text(keyword)

        # Multi-word phrases can be matched directly
        if " " in normalized_keyword:
            if normalized_keyword in arguments_text:
                return keyword

            continue

        # Use word boundaries for single words
        pattern = (
            rf"(?<!\w)"
            rf"{re.escape(normalized_keyword)}"
            rf"(?!\w)"
        )

        if re.search(pattern, arguments_text):
            return keyword

    for pattern in SENSITIVE_ACTION_PATTERNS:
        match = pattern.search(arguments_text)

        if match is not None:
            return match.group(0)

    return None


def find_risky_desktop_input(arguments: dict) -> str | None:
    """Check what is really typed or pressed, not only the stated purpose."""
    text = arguments.get("text")

    if isinstance(text, str):
        match = DESTRUCTIVE_COMMAND.search(text)

        if match is not None:
            return match.group(0).strip()

    keys = arguments.get("keys") or arguments.get("key") or []

    if isinstance(keys, str):
        keys = [keys]

    if any(str(key).strip().casefold() in {"delete", "del"} for key in keys):
        return "Delete key"

    return None


def check_desktop_action_safety(
    arguments: Any,
) -> SecurityDecision:
    """Check whether a desktop action has a sensitive purpose."""

    if not isinstance(arguments, dict):
        return SecurityDecision(
            action=SecurityAction.CONFIRM,
            reason="Desktop action arguments could not be inspected safely.",
        )

    purpose = str(
        arguments.get("purpose", "")
    ).strip()

    if not purpose:
        return SecurityDecision(
            action=SecurityAction.CONFIRM,
            reason="Desktop action purpose is missing.",
        )

    sensitive_keyword = (
        contains_sensitive_action(purpose)
        or next(
            (
                match.group(0)
                for pattern in SENSITIVE_DESKTOP_PATTERNS
                if (match := pattern.search(normalize_action_text(purpose)))
            ),
            None,
        )
        or find_risky_desktop_input(arguments)
    )

    if sensitive_keyword is not None:
        return SecurityDecision(
            action=SecurityAction.CONFIRM,
            reason=(
                "This desktop action may create a sensitive "
                "or irreversible effect: "
                f"{sensitive_keyword}"
            ),
        )

    return SecurityDecision(
        action=SecurityAction.ALLOW,
        reason="Desktop action purpose is not sensitive.",
    )



# Words on Windows buttons that need confirmation, in addition to
# SENSITIVE_ACTION_KEYWORDS. Generic answers such as "Evet" are included,
# because they may confirm a deletion shown in a dialog.
SENSITIVE_ELEMENT_WORDS = {
    "evet", "yes", "tamam", "ok", "onayla", "confirm",
    "kaldır", "uninstall", "biçimlendir", "format", "boşalt", "empty",
    "sıfırla", "reset", "kaydetme", "don't save", "don’t save",
    "oturumu kapat", "sign out", "yeniden başlat", "restart",
    "bilgisayarı kapat", "shut down",
}


def check_element_click_safety(
    arguments: Any,
) -> SecurityDecision:
    """Check the names of the Windows elements that will be pressed."""

    names = arguments.get("names") if isinstance(arguments, dict) else None

    if (
        not isinstance(names, list)
        or not names
        or not all(isinstance(name, str) and name.strip() for name in names)
    ):
        return SecurityDecision(
            action=SecurityAction.CONFIRM,
            reason="Element names could not be inspected safely.",
        )

    for name in names:
        # Lowercasing "İ" leaves an extra dot, and "I" becomes "i", not "ı".
        text = name.casefold().replace("\u0307", "")
        plain = text.replace("ı", "i")
        keyword = contains_sensitive_action(text) or next(
            (
                word for word in SENSITIVE_ELEMENT_WORDS
                if re.search(
                    rf"(?<!\w){re.escape(word.replace('ı', 'i'))}(?!\w)", plain
                )
            ),
            None,
        )

        if keyword is not None:
            return SecurityDecision(
                action=SecurityAction.CONFIRM,
                reason=f"The element '{name}' may have an irreversible effect.",
            )

    return check_desktop_action_safety(arguments)


def check_browser_evaluate_safety(
    arguments: Any,
) -> SecurityDecision:
    # Require structured tool arguments
    if not isinstance(arguments, dict):
        return SecurityDecision(
            action=SecurityAction.CONFIRM,
            reason="Browser evaluate arguments could not be inspected safely.",
        )

    function = str(
        arguments.get("function", "")
    ).strip()

    if not function:
        return SecurityDecision(
            action=SecurityAction.CONFIRM,
            reason="Browser evaluate function is empty.",
        )

    normalized = function.casefold()

    # Block JavaScript that may modify the page, browser state, or external state
    dangerous_patterns = (
        "fetch(",
        "xmlhttprequest",
        "localstorage",
        "sessionstorage",
        "document.cookie",
        ".click(",
        ".submit(",
        ".remove(",
        ".setattribute(",
        ".removeattribute(",
        "document.write",
        "window.open",
        "location.href",
        "location.assign",
        "location.replace",
        "history.pushstate",
        "history.replacestate",
        "eval(",
    )

    if any(
        pattern in normalized
        for pattern in dangerous_patterns
    ):
        return SecurityDecision(
            action=SecurityAction.CONFIRM,
            reason="Browser evaluate may modify browser or page state.",
        )

    # Keep automatic evaluation limited to simple expression-style reads
    if any(
        token in function
        for token in (";", "{", "}")
    ):
        return SecurityDecision(
            action=SecurityAction.CONFIRM,
            reason="Complex browser evaluate code requires confirmation.",
        )

    # Allow common read-only page text access
    read_only_patterns = (
        "innertext",
        "textcontent",
    )

    if any(
        pattern in normalized
        for pattern in read_only_patterns
    ):
        return SecurityDecision(
            action=SecurityAction.ALLOW,
            reason="Read-only browser text evaluation.",
        )

    return SecurityDecision(
        action=SecurityAction.CONFIRM,
        reason="Browser evaluate is not recognized as a safe read-only operation.",
    )


def check_url_safety(url: str) -> SecurityDecision | None:
    # Parse the URL
    try:
        parsed = urlparse(url)

    except Exception:
        return SecurityDecision(
            action=SecurityAction.BLOCK,
            reason="The URL could not be parsed safely.",
        )

    scheme = parsed.scheme.lower()
    hostname = (parsed.hostname or "").lower()

    # Allow only normal web protocols
    if scheme not in {"http", "https"}:
        return SecurityDecision(
            action=SecurityAction.BLOCK,
            reason=f"URL scheme '{scheme}' is not allowed.",
        )

    # Block URLs with embedded credentials
    if parsed.username or parsed.password:
        return SecurityDecision(
            action=SecurityAction.BLOCK,
            reason="URLs with embedded credentials are not allowed.",
        )

    # Ask before accessing localhost
    if hostname in {"localhost", "127.0.0.1", "::1"}:
        return SecurityDecision(
            action=SecurityAction.CONFIRM,
            reason="The browser wants to access a local service.",
        )

    # Check direct IP addresses
    try:
        ip = ipaddress.ip_address(hostname)

        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
        ):
            return SecurityDecision(
                action=SecurityAction.CONFIRM,
                reason=(
                    "The browser wants to access a private "
                    "or local network address."
                ),
            )

    except ValueError:
        # The hostname is a domain name, not an IP address
        pass

    return None


def evaluate_tool_call(
    tool_name: str,
    arguments: Any,
) -> SecurityDecision:

    # Get the default permission for the tool
    permission = TOOL_PERMISSIONS.get(
        tool_name,
        ToolPermission.CONFIRM,
    )

    # Inspect browser evaluate calls separately
    if tool_name == "browser_evaluate":
        return check_browser_evaluate_safety(arguments)

    # Block dangerous tools
    if permission == ToolPermission.BLOCK:
        return SecurityDecision(
            action=SecurityAction.BLOCK,
            reason=f"{tool_name} is blocked for security reasons.",
        )

    # Ask before using tools that always need confirmation
    if permission == ToolPermission.CONFIRM:
        return SecurityDecision(
            action=SecurityAction.CONFIRM,
            reason=f"{tool_name} requires user confirmation.",
        )

    # Allow safe tools directly
    if permission == ToolPermission.ALLOW:
        return SecurityDecision(
            action=SecurityAction.ALLOW,
            reason="Tool is allowed by the security policy.",
        )


    # Check desktop actions separately
    if tool_name in {
        "desktop_click_mouse",
        "desktop_double_click",
        "desktop_right_click",
        "desktop_type_text",
        "desktop_press_key",
        "desktop_hotkey",
    }:
        return check_desktop_action_safety(arguments)

    if tool_name == "close_application":
        if isinstance(arguments, dict) and not arguments.get("force"):
            return SecurityDecision(
                action=SecurityAction.ALLOW,
                reason="The program can ask about unsaved work before it closes.",
            )

        return SecurityDecision(
            action=SecurityAction.CONFIRM,
            reason="Forced closing loses unsaved work.",
        )

    if tool_name == "file_open":
        from core.computer.files import starts_program

        path = arguments.get("path") if isinstance(arguments, dict) else None
        if isinstance(path, str) and not starts_program(path):
            return SecurityDecision(
                action=SecurityAction.ALLOW,
                reason="The file opens in its normal program.",
            )

        return SecurityDecision(
            action=SecurityAction.CONFIRM,
            reason="Opening this file may run a program.",
        )

    if tool_name == "desktop_click_elements":
        return check_element_click_safety(arguments)


    # Check URL safety for conditional tools
    if isinstance(arguments, dict):
        url = arguments.get("url")

        if isinstance(url, str):
            url_decision = check_url_safety(url)

            if url_decision is not None:
                return url_decision

    # Ask before accepting browser dialogs
    if (
        tool_name == "browser_handle_dialog"
        and isinstance(arguments, dict)
    ):
        accept = arguments.get("accept", False)

        if accept:
            return SecurityDecision(
                action=SecurityAction.CONFIRM,
                reason="The browser wants to accept a dialog.",
            )

        return SecurityDecision(
            action=SecurityAction.ALLOW,
            reason="The browser is rejecting a dialog.",
        )

    # Check browser tab actions
    if (
        tool_name == "browser_tabs"
        and isinstance(arguments, dict)
    ):
        tab_action = str(
            arguments.get("action", "")
        ).lower()

        if tab_action in {
            "list",
            "select",
            "close",
            "new",
        }:
            return SecurityDecision(
                action=SecurityAction.ALLOW,
                reason="Safe browser tab action.",
            )

    # Check browser actions that may create an external effect
    if tool_name in {
        "browser_click",
        "browser_press_key",
        "browser_select_option",
        "browser_type",
        "browser_fill_form",
        "browser_drag",
    }:
        sensitive_keyword = contains_sensitive_action(
            arguments
        )

        if sensitive_keyword is not None:
            return SecurityDecision(
                action=SecurityAction.CONFIRM,
                reason=(
                    "This browser action may create a sensitive "
                    "or irreversible external effect: "
                    f"{sensitive_keyword}"
                ),
            )

    # Allow the action if no risk was found
    return SecurityDecision(
        action=SecurityAction.ALLOW,
        reason="No security risk was detected.",
    )
