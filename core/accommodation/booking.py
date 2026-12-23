"""Booking.com page recognition and price parsing."""
import re
from urllib.parse import parse_qs, urlparse

from core.research.comparison_state import SourceStatus
from core.research.evidence import ObservationStore

from .state import HotelState


def is_results_url(url: str) -> bool:
    try:
        page = urlparse(url)
        return (
            page.hostname in {"booking.com", "www.booking.com"}
            and page.path.startswith("/searchresults")
        )
    except ValueError:
        return False


def booking_price_rows(page_text):
    rows = []

    amount = r"(\d+(?:\.\d{3})*)(?![\d,]|\.\d)"

    cards = re.finditer(
        r'(?m)^([ \t]*)- listitem "[^\n]+, Tesis"[^\n]*\n'
        r'((?:\1[ \t]+[^\n]*\n?)*)',
        page_text,
    )

    for card in cards:
        text = card[2]

        # Find the hotel title and its clickable reference
        link = re.search(
            r'- link "([^"\n]+) Yeni pencerede açılır"'
            r'[^\n]*?\[ref=([\w-]+)\]'
            r'[^\n]*\n[ \t]*- /url: https://(?:www\.)?booking\.com/hotel/',
            text,
        )

        # Extract stay information
        stay = re.search(
            r"\d+ gece, \d+ yetişkin[^\n]*",
            text
        )

        # Extract the current or discounted price
        price = re.search(
            r"(?:\]: Fiyat|Yeni fiyat) TL " + amount,
            text
        )

        # Extract additional taxes
        tax = re.search(
            r"\+TL " + amount + r" vergi ve ücretler",
            text
        )

        if not (link and stay and price):
            continue

        if not tax and "Vergi ve ücretler dahil" not in text:
            continue

        # Calculate the actual total price
        total = int(price[1].replace(".", ""))

        if tax:
            total += int(tax[1].replace(".", ""))

        rows.append(
            f'- link "{link[1]}" [ref={link[2]}] | '
            f'{stay[0]} | vergi dahil toplam {total} TL'
        )

    return "\n".join(rows)


def booking_hotel_key(url):
    page = urlparse(url)

    if page.hostname not in {"booking.com", "www.booking.com"}:
        return None

    path = page.path.rstrip("/")

    if not re.fullmatch(r"/hotel/[^/]+/[^/]+", path):
        return None

    # Normalize hotel URLs across different languages
    return re.sub(
        r"(?:\.[a-z]{2}(?:-[a-z]{2,4})?)?\.html$",
        "",
        path,
        flags=re.I
    )


def finish_if_listed(state: HotelState | None, observations: ObservationStore) -> bool:
    if state is None or not state.list_hotel_offers:
        return False

    source = state.get_researching_source_state()
    observation_id = observations.current_observation_id

    if (
        source is None
        or source.source != "Booking"
        or not observation_id
    ):
        return False

    try:
        observation = observations.require_current(
            observation_id
        )

        page = urlparse(observation.page_url)

    except ValueError:
        return False

    # Check the Booking domain
    if page.hostname not in {"booking.com", "www.booking.com"}:
        return False

    # Check the search results page
    if not re.fullmatch(
        r"/searchresults(?:\.[a-z-]+)?\.html/?",
        page.path,
        re.I
    ):
        return False

    # Check requested search parameters
    criteria = state.criteria["booking_list"]

    params = parse_qs(
        page.query,
        keep_blank_values=True
    )

    keys = (
        "checkin",
        "checkout",
        "group_adults",
        "no_rooms"
    )

    # Check the destination and visible results
    city = re.escape(criteria["city"].strip())

    city = re.sub(r"[oOøØ]", "[oø]", city)

    title_pattern = (
        r'heading "(?:Arama sonuçları güncellendi\.\s*)?'
        rf'{city}\s*:\s*[1-9][\d., ]*'
        rf'\s+(?:tesis|propert(?:y|ies))\b'
    )

    hotel_pattern = (
        r"""(?m)^[ \t]*- /url:[ \t]*['"]?"""
        r"(?:(?:https?:)?//(?:www\.)?booking\.com)?"
        r"/hotel/[^/\s]+/\S+"
    )

    checks = {
        key: params.get(key) == [str(criteria[key])]
        for key in keys
    }

    checks["children"] = (
        params.get("group_children", ["0"]) == ["0"]
    )

    checks["title"] = bool(
        re.search(
            title_pattern,
            observation.page_text,
            re.I
        )
    )

    checks["hotel_link"] = bool(
        re.search(
            hotel_pattern,
            observation.page_text
        )
    )

    print("[HotelDebug]", checks)

    if not all(checks.values()):
        return False

    # Complete the source
    completed = state.complete_source(
        source.source,
        SourceStatus.COMPLETED,
        "Booking results match the request.",
        hotel_listing_observation_id=observation_id,
    )

    print("[HotelDebug] completed =", completed)

    if completed:
        print("[HotelResults] Booking results are visible.")

    return completed
