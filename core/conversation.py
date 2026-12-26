"""Recognize replies that leave, resume or replace an unfinished request."""

import re

from core.flight.route_extractor import extract_flight_request
from core.research.source_planner import (
    SOURCE_DOMAINS,
    allows_automatic_source_choice,
    extract_explicit_sources,
    extract_requested_source_count,
)
from core.research.task_classifier import (
    TaskType,
    classify_task,
    is_flight_request,
    normalize_text,
)


CANCEL_HINT = "Vazgeçmek için 'iptal' yazabilirsin."

_ENGLISH_CANCEL = {"cancel", "cancel it", "stop", "never mind", "nevermind", "forget it"}
_CANCEL = _ENGLISH_CANCEL | {
    "iptal", "iptal et", "iptal edelim", "vazgec", "vazgectim", "bosver",
    "bos ver", "birak", "dur", "durdur", "istemiyorum",
    "aramayi iptal et", "arastirmayi iptal et", "aramayi birak", "arastirmayi birak",
}

_CONTINUE = {
    "devam", "devam et", "devam edelim", "devam edebilirsin", "kaldigin yerden devam et",
    "arastirmaya devam et", "aramaya devam et", "continue", "continue research", "go on",
}

# Without any other word, these only refer to the research that already exists.
_FOLLOW_UP_WORDS = re.compile(
    r"(?:en|ucuz\w*|uygun\w*|iyi\w*|mantikli\w*|avantajli\w*|fiyat\w*|hangi\w*|"
    r"peki|simdi|bana|bir|bu|bunlar\w*|onlar\w*|sonuc\w*|secenek\w*|teklif\w*|"
    r"havaliman\w*|karsilastir\w*|kiyasla\w*|arastir\w*|goster\w*|listele\w*|soyle\w*|"
    r"bul\w*|sec\w*|ver|ne|nedir|olan\w*|olsun|daha|mi|ve|de|da|lutfen|"
    r"cheapest|best|which|one|is|the|show|me|compare|them|option|please)"
)


def _plain(prompt: str) -> str:
    text = normalize_text(prompt).replace("\u0307", "")
    return " ".join(re.findall(r"[\w']+", text))


def is_cancel_request(prompt: str) -> bool:
    return _plain(prompt) in _CANCEL


def is_continue_request(prompt: str) -> bool:
    return _plain(prompt) in _CONTINUE


def cancel_message(prompt: str) -> str:
    if _plain(prompt) in _ENGLISH_CANCEL:
        return "Okay, I cancelled it. You can type a new request."
    return "Tamam, iptal ettim. Yeni bir istek yazabilirsin."


def is_research_follow_up(prompt: str) -> bool:
    """True for "en ucuzu hangisi?", which names no new thing to research."""
    return classify_task(prompt) == TaskType.COMPARISON and all(
        _FOLLOW_UP_WORDS.fullmatch(word) for word in _plain(prompt).split()
    )


def is_direct_action(prompt: str) -> bool:
    return classify_task(prompt) == TaskType.ACTION


def is_new_request(prompt: str) -> bool:
    """True when the message clearly asks for something else.

    Plain statements are not enough, because they may be an unclear answer to
    the question that is still open.
    """
    if is_flight_request(prompt) or is_direct_action(prompt):
        return True
    return classify_task(prompt) == TaskType.COMPARISON and not is_research_follow_up(prompt)


def names_full_route(prompt: str) -> bool:
    if not is_flight_request(prompt):
        return False
    request = extract_flight_request(prompt)
    return bool(request.departure_city and request.arrival_city)


def answers_source_question(prompt: str) -> bool:
    return bool(
        extract_explicit_sources(prompt, list(SOURCE_DOMAINS))
        or allows_automatic_source_choice(prompt)
        or extract_requested_source_count(prompt) is not None
    )
