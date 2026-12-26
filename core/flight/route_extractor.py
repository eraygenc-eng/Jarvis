
import re

from collections.abc import Callable
from dataclasses import dataclass

from core.flight.flight_request import FlightRequest
from core.airport_resolver import normalize_city


# Match routes separated by a hyphen
HYPHEN_ROUTE_PATTERN = re.compile(
    r"(?P<departure>[^\W\d_]+)\s*[-–—]\s*"
    r"(?P<arrival>[^\W\d_]+)(?=\s+(?:arası|için)\b|\s*$)",
    re.IGNORECASE,
)


# City names that contain a space. Other such names are found by their capital
# letters, or later in the airport database.
MULTI_WORD_CITIES = {
    "new york", "new orleans", "new delhi", "yeni delhi", "los angeles",
    "las vegas", "san francisco", "san diego", "san jose", "san antonio",
    "san juan", "san salvador", "santa cruz", "santo domingo", "salt lake city",
    "kansas city", "mexico city", "fort lauderdale", "st petersburg",
    "saint petersburg", "sankt petersburg", "st louis", "buenos aires",
    "rio de janeiro", "sao paulo", "belo horizonte", "porto alegre",
    "panama city", "quebec city", "cape town", "port elizabeth", "port louis",
    "addis ababa", "dar es salaam", "sharm el sheikh", "sarm el seyh",
    "abu dhabi", "abu dabi", "ras al khaimah", "tel aviv", "kuala lumpur",
    "hong kong", "ho chi minh", "ho chi minh city", "phnom penh", "chiang mai",
    "siem reap", "gold coast", "alice springs", "la paz", "el salvador",
    "den haag", "le havre", "palma de mallorca", "las palmas", "nur sultan",
}

# Only used to recognize "istanbul frankfurt bilet bak" as a flight request.
COMMON_CITIES = {
    "istanbul", "ankara", "izmir", "antalya", "adana", "trabzon", "bodrum",
    "dalaman", "gaziantep", "kayseri", "konya", "samsun", "diyarbakir",
    "erzurum", "van", "london", "londra", "paris", "berlin", "frankfurt",
    "munih", "munchen", "munich", "hamburg", "koln", "dusseldorf", "stuttgart",
    "viyana", "wien", "vienna", "amsterdam", "bruksel", "brussels", "zurih",
    "zurich", "cenevre", "geneva", "roma", "rome", "milano", "milan",
    "venedik", "venice", "napoli", "madrid", "barselona", "barcelona",
    "lizbon", "lisbon", "atina", "athens", "selanik", "sofya", "belgrad",
    "budapeste", "budapest", "prag", "prague", "varsova", "warsaw", "bukres",
    "kopenhag", "stockholm", "oslo", "helsinki", "dublin", "moskova", "moscow",
    "tiflis", "baku", "dubai", "doha", "kahire", "cairo", "tokyo", "seul",
    "bangkok", "singapur", "singapore", "toronto", "chicago", "miami", "boston",
}

# Words around a route that are never part of a city name
ROUTE_STOP_WORDS = set("""
    jarvis hey merhaba selam lutfen bana bize benim bizim icin ile ve veya ya da
    bir iki uc dort bes alti kisi kisilik yetiskin cocuk bebek yolcu adet tane
    en ucuz ucuza uygun hizli iyi direkt aktarmasiz aktarmali ekonomi business
    ucak ucagi ucus ucusu ucuslari ucuslar ucuslarini bilet bileti biletleri
    biletini biletlerini biletler sefer seferi seferleri rezervasyon fiyat fiyati fiyatlari
    fiyatlarini bul bulur bulun bulsana bak bakar baksana bakalim ara arar arat
    ariyorum listele goster getir karsilastir arastir al istiyorum lazim misin
    musun mi mu var varsa arasi arasinda arasindaki uzerinden sitesinden
    gidis donus gidisi donusu gidip donecek tek yon cift
    bugun yarin aksam sabah ogle gece hafta haftaya gelecek onumuzdeki bu ay
    sonu sonra once tarih tarihi tarihinde tarihli gunu arasinda
    ocak subat mart nisan mayis haziran temmuz agustos eylul ekim kasim aralik
    pazartesi sali carsamba persembe cuma cumartesi pazar
    pegasus pegasustan google flights enuygun ucuzabilet skyscanner kayak thy ajet
    from to the a an for me please find search show book cheap cheapest flight
    flights ticket tickets one way round trip direct nonstop between and on in
    january february march april may june july august september october november
    december today tomorrow next week adult adults passenger passengers
""".split())

MAX_CITY_WORDS = 4

ROUTE_TOKEN = re.compile(
    r"(?P<word>[^\W\d_]+)(?:['’](?P<suffix>[^\W\d_]+))?"
    r"|(?P<hyphen>[-–—])|(?P<other>[^\s])"
)


@dataclass
class RouteSide:
    """The words that may form one city name."""

    words: list[str]

    # A name before a suffix or hyphen ends at the last word, for example
    # "acilen New York'tan". A name after a hyphen starts at the first word.
    ends_at_last_word: bool = True

    def candidates(self) -> list[str]:
        """Return possible names, longest first."""
        sizes = range(min(len(self.words), MAX_CITY_WORDS), 0, -1)
        return [
            " ".join(self.words[-size:] if self.ends_at_last_word else self.words[:size])
            for size in sizes
        ]

    def best_guess(self) -> str:
        """Choose a name without the airport database."""
        for name in self.candidates():
            words = name.split()
            if normalize_city(name) in MULTI_WORD_CITIES or all(
                word[0].isupper() for word in words
            ):
                return name
        return self.candidates()[-1]


def _is_stop_word(word: str) -> bool:
    return normalize_city(word) in ROUTE_STOP_WORDS


def _route_tokens(prompt: str) -> list[dict]:
    # Airport codes in parentheses are read separately
    text = re.sub(r"\([^)]*\)", " ", prompt)
    text = re.sub(r"\b(St)\.", r"\1", text, flags=re.IGNORECASE)
    return [match.groupdict() for match in ROUTE_TOKEN.finditer(text)]


def _city_words(tokens: list[dict], start: int, step: int) -> list[str]:
    """Collect neighboring words until something that is not part of a name."""
    words = []
    index = start

    while 0 <= index < len(tokens):
        token = tokens[index]

        if not token["word"] or _is_stop_word(token["word"]):
            break

        # Going backward, a suffix ends the previous name.
        if step < 0 and token["suffix"] and index != start:
            break

        words.append(token["word"])

        if step > 0 and token["suffix"]:
            break

        index += step

    return words[::step]


def _suffix_role(suffix: str | None) -> str | None:
    suffix = normalize_city(suffix) if suffix else None

    if suffix in {"dan", "den", "tan", "ten"}:
        return "departure"
    if suffix in {"ya", "ye", "a", "e"}:
        return "arrival"
    return None


def find_suffix_route(prompt: str) -> tuple[RouteSide, RouteSide] | None:
    """Read "New York'tan İstanbul'a", in either order."""
    tokens = _route_tokens(prompt)
    sides = []

    for index, token in enumerate(tokens):
        role = _suffix_role(token["suffix"])

        if role and not _is_stop_word(token["word"]):
            sides.append((role, RouteSide(_city_words(tokens, index, -1))))

    # Prefer neighbors in the usual order, then a single reversed pair.
    for first, second in zip(sides, sides[1:]):
        if first[0] == "departure" and second[0] == "arrival":
            return first[1], second[1]

    if [role for role, _ in sides] == ["arrival", "departure"]:
        return sides[1][1], sides[0][1]

    return None


def find_hyphen_route(prompt: str) -> tuple[RouteSide, RouteSide] | None:
    """Read "İstanbul-New York arası"."""
    tokens = _route_tokens(prompt)

    for index, token in enumerate(tokens):
        if not token["hyphen"]:
            continue

        departure = _city_words(tokens, index - 1, -1)
        arrival = _city_words(tokens, index + 1, 1)

        if departure and arrival:
            return RouteSide(departure), RouteSide(arrival, ends_at_last_word=False)

    return None


def find_spaced_route(prompt: str) -> tuple[str, str] | None:
    """Read "İstanbul Frankfurt", when the words form exactly two names."""
    tokens = _route_tokens(prompt)
    index = 0

    while index < len(tokens):
        words = _city_words(tokens, index, 1)

        if len(words) < 2:
            index += len(words) or 1
            continue

        cities = []
        start = 0

        while start < len(words):
            size = next(
                (
                    size for size in range(MAX_CITY_WORDS, 1, -1)
                    if normalize_city(" ".join(words[start:start + size])) in MULTI_WORD_CITIES
                    and start + size <= len(words)
                ),
                1,
            )
            cities.append(" ".join(words[start:start + size]))
            start += size

        if len(cities) == 2:
            return cities[0], cities[1]

        index += len(words)

    return None


def has_known_city_route(prompt: str) -> bool:
    """True when both names are certainly cities, not teams or artists."""
    route = find_hyphen_route(prompt)
    names = tuple(side.best_guess() for side in route) if route else find_spaced_route(prompt)

    return names is not None and all(
        normalize_city(name) in COMMON_CITIES | MULTI_WORD_CITIES for name in names
    )


def verify_route_names(
    prompt: str,
    find_matches: Callable[[list[str]], list[str]],
) -> tuple[str | None, str | None]:
    """Choose the longest name on each side that the airport database knows."""
    route = find_suffix_route(prompt) or find_hyphen_route(prompt)

    if route is None:
        return None, None

    known = {
        normalize_city(name)
        for name in find_matches([name for side in route for name in side.candidates()])
    }

    return tuple(
        next(
            (name for name in side.candidates() if normalize_city(name) in known),
            side.best_guess(),
        )
        for side in route
    )


def split_route_words(prompt: str) -> list[str]:
    words = re.findall(r"[^\W\d_]+", prompt)

    return words


def build_city_candidates(words: list[str], max_words: int = 4) -> list[str]:
    # Store possible city names
    candidates = []

    # Start from each word
    for start in range(len(words)):

        # Try different city name lengths
        for size in range(1, max_words + 1):

            if start + size > len(words):
                break

            # Combine neighboring words
            candidate = " ".join(words[start:start + size])
            candidates.append(candidate)

    return candidates


def locate_city_matches(words: list[str], matches: list[str]) -> list[tuple[int, str]]:
    # Store city names with their positions
    locations = []
    used_positions = set()

    # Longer names first, so "York" is not found again inside "New York"
    for city in sorted(matches, key=lambda name: len(name.split()), reverse=True):
        city_length = len(city.split())

        for start in range(len(words) - city_length + 1):
            positions = set(range(start, start + city_length))
            phrase = " ".join(words[start:start + city_length])

            if normalize_city(phrase) != normalize_city(city) or positions & used_positions:
                continue

            # Months and words such as "bana" can also be place names
            if city_length == 1 and _is_stop_word(phrase):
                continue

            locations.append((start, city))
            used_positions |= positions

    # Sort cities by their position
    locations.sort(key=lambda item: item[0])

    return locations


def detect_city_role(prompt: str, city: str) -> str | None:
    # Find a Turkish direction suffix after the city. The database returns
    # names without Turkish letters, so compare both in the same form.
    pattern = rf"(?<!\w){re.escape(normalize_city(city))}['’](\w+)"

    match = re.search(pattern, normalize_city(prompt))

    # Return None if no direction suffix is found
    return _suffix_role(match.group(1)) if match else None


def determine_route(prompt: str, locations: list[tuple[int, str]]) -> tuple[str | None, str | None]:

    # Require exactly two city matches
    if len(locations) != 2:
        return None, None

    first_city = locations[0][1]
    second_city = locations[1][1]

    # Detect Turkish direction suffixes
    first_role = detect_city_role(prompt, first_city)
    second_role = detect_city_role(prompt, second_city)

    # Cities are already in departure-arrival order
    if first_role == "departure" and second_role == "arrival":
        return first_city, second_city

    # Cities are in reverse order
    if first_role == "arrival" and second_role == "departure":
        return second_city, first_city

    # Use word order when there are no direction suffixes
    if first_role is None and second_role is None:
        return first_city, second_city

    # Do not guess when direction information is incomplete
    return None, None


def extract_verified_route(prompt: str, city_matches: list[str]) -> tuple[str | None, str | None]:

    # Split the request into words
    words = split_route_words(prompt)

    # Find city positions
    locations = locate_city_matches(words, city_matches)

    # Determine departure and arrival
    return determine_route(prompt, locations)


def extract_flight_request(prompt: str) -> FlightRequest:
    """
    Extract flight route information from a user request.
    """

    # Create a new flight request
    request = FlightRequest(original_prompt=prompt)

    # Extract airport codes explicitly provided in parentheses
    iata_codes = re.findall(r"\(([A-Za-z]{3})\)", prompt)

    # Store departure and arrival airport codes in route order
    if len(iata_codes) == 2:
        request.departure_airports = [iata_codes[0].upper()]
        request.arrival_airports = [iata_codes[1].upper()]

    # Try direction suffixes first, then a hyphen
    route = find_suffix_route(prompt) or find_hyphen_route(prompt)

    if route is not None:
        request.departure_city, request.arrival_city = (
            side.best_guess() for side in route
        )
        return request

    # Finally try two city names separated only by a space
    spaced = find_spaced_route(prompt)

    if spaced is not None:
        request.departure_city, request.arrival_city = spaced

    return request
