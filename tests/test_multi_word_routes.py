"""City names with spaces, and routes that are separated only by a space."""
from unittest.mock import MagicMock, patch

import pytest

from core.airport_resolver import normalize_city
from core.flight import flight_preprocessor
from core.flight.route_extractor import extract_flight_request, extract_verified_route
from core.research.task_classifier import is_flight_request

ROUTES = [
    ("İstanbul Frankfurt uçak bileti bak", "İstanbul", "Frankfurt"),
    ("bana en ucuz istanbul frankfurt uçak bileti bul", "istanbul", "frankfurt"),
    ("15 Ocak İstanbul New York uçak bileti bul", "İstanbul", "New York"),
    ("new york istanbul uçak bileti bul", "new york", "istanbul"),
    ("New York Los Angeles uçuş bul", "New York", "Los Angeles"),
    ("New York'tan İstanbul'a uçak bileti bul", "New York", "İstanbul"),
    ("İstanbul'dan New York'a uçak bileti bul", "İstanbul", "New York"),
    ("jarvis bana san francisco'dan istanbul'a uçuş bul", "san francisco", "istanbul"),
    ("New York'a İstanbul'dan uçak bileti bul", "İstanbul", "New York"),
    ("İstanbul'dan yarın Londra'ya uçak bileti bul", "İstanbul", "Londra"),
    ("Pegasus'tan İstanbul'dan Londra'ya uçak bileti bak", "İstanbul", "Londra"),
    ("İstanbul-New York arası uçak bileti bul", "İstanbul", "New York"),
    ("New York - İstanbul arası uçak bileti bul", "New York", "İstanbul"),
    ("İstanbul (IST) - New York (JFK) uçak bileti", "İstanbul", "New York"),
    ("İstanbul'dan Rio de Janeiro'ya uçuş bul", "İstanbul", "Rio de Janeiro"),
    ("Abu Dabi İstanbul gidiş-dönüş uçak bileti bul", "Abu Dabi", "İstanbul"),
]


@pytest.mark.parametrize("prompt, departure, arrival", ROUTES)
def test_route_is_read_from_text(prompt, departure, arrival):
    request = extract_flight_request(prompt)
    assert (request.departure_city, request.arrival_city) == (departure, arrival)


@pytest.mark.parametrize("prompt", [
    "Londra'ya uçuş bul", "en ucuz uçak bileti bul", "gidiş-dönüş uçak bileti bul",
    "Paris uçak bileti bul", "New York uçak bileti bul",
])
def test_missing_city_is_not_guessed(prompt):
    request = extract_flight_request(prompt)
    assert request.departure_city is None and request.arrival_city is None


def test_database_match_ignores_a_city_inside_a_longer_name():
    route = extract_verified_route(
        "New York İstanbul uçak bileti bak", ["york", "new york", "istanbul"]
    )
    assert route == ("new york", "istanbul")
    # The database has no Turkish letters, but the request does.
    route = extract_verified_route("Münih'e Zürih'ten uçuş", ["munih", "zurih"])
    assert route == ("zurih", "munih")


def prepare(prompt, known):
    def matches(conn, names):
        return [n for n in map(normalize_city, names) if n in known]

    with (
        patch.object(flight_preprocessor, "get_db_connection", MagicMock()),
        patch.object(flight_preprocessor, "find_city_matches", matches),
        patch.object(flight_preprocessor, "resolve_city", return_value={"status": "not_found"}),
    ):
        flight = flight_preprocessor.prepare_flight_request(prompt)["flight_request"]
    return flight.departure_city, flight.arrival_city


def test_database_decides_the_length_of_a_name():
    known = {"ankara", "istanbul", "york", "new york", "des moines", "frankfurt"}
    # An ordinary word before the city is dropped.
    assert prepare("Acilen Ankara'dan İstanbul'a uçak bileti bul", known) == ("Ankara", "İstanbul")
    # A name that is not in the built-in list is still complete.
    assert prepare("istanbul'dan des moines'e uçak bileti bul", known) == ("istanbul", "des moines")
    assert prepare("istanbul-frankfurt acil uçak bileti", known) == ("istanbul", "frankfurt")
    # Names unknown to the airport table are kept as written.
    assert prepare("İstanbul Viyana uçak bileti bul", known) == ("İstanbul", "Viyana")


def test_ticket_requests_without_the_word_flight():
    for prompt in (
        "istanbul frankfurt bilet bak", "İstanbul'dan New York'a bilet bul",
        "İstanbul-New York arası bilet bul",
    ):
        assert is_flight_request(prompt), prompt
    for prompt in (
        "Galatasaray Fenerbahçe bilet bul", "istanbul ankara tren bileti bul",
        "Tarkan konser bileti bul",
    ):
        assert not is_flight_request(prompt), prompt
