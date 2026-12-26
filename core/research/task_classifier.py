import re
from enum import Enum
from core.flight.route_extractor import (
    HYPHEN_ROUTE_PATTERN,
    find_suffix_route,
    has_known_city_route,
)


class TaskType(str, Enum):
    # Direct action requested by the user
    ACTION = "action"

    # User wants a specific piece of information
    LOOKUP = "lookup"

    # User wants multiple options researched and compared
    COMPARISON = "comparison"



TURKISH_CHAR_MAP = str.maketrans({
    "ç": "c",
    "ğ": "g",
    "ı": "i",
    "ö": "o",
    "ş": "s",
    "ü": "u",
})


def normalize_text(text: str) -> str:
    # Normalize Turkish characters and letter casing
    return text.casefold().translate(TURKISH_CHAR_MAP).strip()


TURKISH_SUFFIXES = [
    # Plural suffixes
    "lar",
    "ler",

    # Common case and possessive suffixes
    "i",
    "u",
    "a",
    "e",
    "in",
    "un",
    "ni",
    "nu",
    "nin",
    "nun",
    "da",
    "de",
    "dan",
    "den",
    "tan",
    "ten",

    # Common plural combinations
    "lari",
    "leri",
    "larin",
    "lerin",
    "larini",
    "lerini",
    "lara",
    "lere",
    "larda",
    "lerde",
    "lardan",
    "lerden",

    # Common combined possessive / case suffixes
    "ini",
    "unu",
    "sini",
    "sunu",


    # Buffer consonant suffixes
    "yi",
    "yu",
    "ya",
    "ye",
    "yin",
    "yun",
]


ENGLISH_SUFFIXES = [
    # Common English plural suffixes
    "s",
    "es",

    # Common English possessive suffix
    "'s",
]


def contains_keyword(text: str, keyword: str) -> bool:
    # Normalize both values before matching
    normalized_text = normalize_text(text)
    normalized_keyword = normalize_text(keyword)

    # Match the exact keyword first
    exact_pattern = rf"(?<!\w){re.escape(normalized_keyword)}(?!\w)"

    if re.search(exact_pattern, normalized_text):
        return True


    # Support common Turkish and English suffixes
    allowed_suffixes = TURKISH_SUFFIXES + ENGLISH_SUFFIXES

    suffix_pattern = "|".join(
        re.escape(suffix)
        for suffix in allowed_suffixes
    )

    inflected_pattern = (
        rf"(?<!\w)"
        rf"{re.escape(normalized_keyword)}"
        rf"(?:{suffix_pattern})"
        rf"(?!\w)"
    )

    return re.search(inflected_pattern, normalized_text) is not None


COMPARISON_KEYWORDS = [
    # Turkish comparison phrases
    "en ucuz",
    "en uygun",
    "en iyi",
    "en mantıklı",
    "en avantajlı",
    "karşılaştır",
    "kıyasla",
    "alternatifleri",
    "hangisi daha iyi",
    "hangisi daha ucuz",

    # English comparison phrases
    "cheapest",
    "best option",
    "best choice",
    "most affordable",
    "compare",
    "comparison",
    "alternatives",
    "which is better",
    "which is cheaper",
]


RESEARCH_KEYWORDS = [
    "araştır",
    "araştırma yap",
    "fiyat araştır",
    "seçenek bul",
    "research",
    "search for options",
    "find options",
    "look for options",
]

FLIGHT_SEARCH_KEYWORDS = [
    # Turkish flight search requests
    "ucak bileti bul",
    "ucus bul",
    "ucus ara",

    # English flight search requests
    "find a flight",
    "find flight",
    "search flights",
    "search for a flight",
]


FLIGHT_TOPIC_KEYWORDS = [
    # Turkish flight words
    "ucak",
    "ucus",

    # English flight words
    "flight",
    "flights",
    "airfare",
]

FLIGHT_REQUEST_KEYWORDS = [
    # Turkish request words
    "bilet",
    "bul",
    "ara",
    "ariyorum",
    "en ucuz",
    "en uygun",
    "karsilastir",
    "rezervasyon",
    "satin al",
    "listele",

    # English request words
    "ticket",
    "find",
    "search",
    "compare",
    "cheapest",
    "book",
]


ACTION_KEYWORDS = [
    # Turkish action phrases
    "satın al",
    "bilet al",
    "rezervasyon yap",
    "rezerve et",
    "gönder",
    "aç",
    "kapat",
    "tıkla",

    # English action phrases
    "buy",
    "book",
    "reserve",
    "send",
    "open",
    "close",
    "click",
]


def classify_task(prompt: str) -> TaskType:
    # Check comparison intent first
    for keyword in COMPARISON_KEYWORDS:
        if contains_keyword(prompt, keyword):
            return TaskType.COMPARISON

    # A request to research options needs the structured workflow
    for keyword in RESEARCH_KEYWORDS:
        if contains_keyword(prompt, keyword):
            return TaskType.COMPARISON

    
    # Detect flight requests written in different ways
    if is_flight_request(prompt):

        # Keep direct booking requests as actions
        booking_keywords = [
            "bilet al",
            "satin al",
            "rezervasyon yap",
            "rezerve et",
            "book",
            "buy",
            "reserve",
        ]

        # Check if the user wants to book a ticket
        for keyword in booking_keywords:
            if contains_keyword(prompt, keyword):
                return TaskType.ACTION

        # Other flight searches use the research workflow
        return TaskType.COMPARISON


    # Check direct action intent
    for keyword in ACTION_KEYWORDS:
        if contains_keyword(prompt, keyword):
            return TaskType.ACTION

    # Use lookup as the default task type
    return TaskType.LOOKUP


def is_flight_request(prompt: str) -> bool:
    """
    Check if the user requests a flight-related task.
    """

    # Check known flight search phrases
    for keyword in FLIGHT_SEARCH_KEYWORDS:
        if contains_keyword(prompt, keyword):
            return True

    # Check if the request mentions flights
    has_flight_topic = any(
        contains_keyword(prompt, keyword)
        for keyword in FLIGHT_TOPIC_KEYWORDS
    )

    # Check if the user wants a flight-related action
    has_flight_request = any(
        contains_keyword(prompt, keyword)
        for keyword in FLIGHT_REQUEST_KEYWORDS
    )

    if has_flight_topic and has_flight_request:
        return True

    # Infer a flight search from a route and a ticket request.
    if not contains_keyword(prompt, "bilet"):
        return False

    other_ticket_types = ("tren", "otobüs", "feribot", "konser", "sinema", "tiyatro", "maç")
    if any(contains_keyword(prompt, word) for word in other_ticket_types):
        return False

    ticket_actions = ("bak", "bul", "ara", "arıyorum", "listele", "karşılaştır", "en ucuz", "en uygun", "al")
    if not any(contains_keyword(prompt, word) for word in ticket_actions):
        return False

    return bool(
        find_suffix_route(prompt)
        or HYPHEN_ROUTE_PATTERN.search(prompt)
        or has_known_city_route(prompt)
    )