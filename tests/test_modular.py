"""Offline tests. No real sites, desktop actions, database, API keys or bookings."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import urlsplit

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool
from mcp.types import CallToolResult, TextContent

# PyAutoGUI normally opens X11 at import time on Linux.
if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
    sys.modules.setdefault("pyautogui", ModuleType("pyautogui"))

from core.agent import JarvisAgent
from core.accommodation.agent import HotelAgent
from core.accommodation.browser import HotelBrowserManager
from core.accommodation.booking import booking_hotel_key, booking_price_rows, finish_if_listed
from core.accommodation.planning import plan_listing
from core.accommodation.state import HotelState
from core.accommodation.tabs import BookingTabs, requested_count
from core.flight import agent, browser, policy
from core.research.comparison_state import ComparisonState, SourceStatus
from core.research.evidence import ObservationStore
from core.research.research_controller import ResearchController
from core.research.research_state import ResearchState
from core.research.source_planner import get_source_domain
from core.router import HotelWorkflowError, JarvisRouter, Workflow, route
from core.security import policy as shared_policy
from core.tools.browser import BrowserManager


HOTEL = "Booking üzerinden Viyana için 15 Ocak 2027 giriş, 17 Ocak 2027 çıkış, 2 yetişkin ve 1 oda otel araştır."
FOLLOW = ("Şu anda açık olan arama sonuçlarından iki gecelik toplam fiyatı 5.000 TL ile "
          "7.000 TL arasında olan iki farklı oteli ayrı sekmelerde aç ve talimatımı bekle.")
CRITERIA = dict(city="Viyana", checkin="2027-01-15", checkout="2027-01-17", group_adults=2, no_rooms=1)
RESULTS = "https://www.booking.com/searchresults.tr.html?checkin=2027-01-15&checkout=2027-01-17&group_adults=2&no_rooms=1"
FLIGHT = ("20 Ocak 2027 gidiş 25 Ocak 2027 dönüş, 2 yetişkin için "
          "İstanbul-Frankfurt arası uçak bileti ara. Pegasus üzerinden listele.")
FLIGHT_CRITERIA = dict(origin="SAW", destination="FRA", passengers=2, departure_date="2027-01-20",
                       return_date="2027-01-25", trip_type="round_trip")
FLIGHT_PAGE = ("- listitem [ref=a1]:\n  - text: SAW 08:05 FRA 10:50 direkt 3 sa 45 dk 5.800 TL\n"
               "- listitem [ref=a2]:\n  - text: SAW 14:25 FRA 17:10 1 aktarma 6.700 TL")
SITES = {
    "Pegasus": "https://web.flypgs.com/booking?language=tr",
    "Google Flights": "https://www.google.com/travel/flights/search?tfs=example",
    "Ucuzabilet": "https://www.ucuzabilet.com/dis-hat-arama-sonuc?from=SAW&to=FRA",
    "Enuygun": "https://www.enuygun.com/ucak-bileti/",
}


def card(name, ref, price, taxes):
    return (
        f'- listitem "{name}, Tesis":\n'
        f'  - link "{name} Yeni pencerede açılır" [ref={ref}]:\n'
        f'    - /url: https://www.booking.com/hotel/at/{name}.tr.html?sid=test\n'
        f'  - text: 2 gece, 2 yetişkin\n'
        f'  - generic [ref=p{ref}]: Fiyat TL {price}\n'
        f'  - text: {taxes}\n'
    )


PAGE = ('- heading "Viyana: 3 tesis"\n'
        + card("Alfa", "e1", "5.100", "+TL 400 vergi ve ücretler")
        + card("Beta", "e2", "6.700", "Vergi ve ücretler dahil")
        + card("Gama", "e3", "6.900", "+TL 300 vergi ve ücretler"))


def tool_request(name, ident, **arguments):
    return AIMessage(content="", tool_calls=[dict(name=name, args=arguments, id=ident)])


class Model(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


class FakeLLM:
    def __init__(self, *steps):
        self.model = Model(responses=list(steps) or [AIMessage(content="ok")])

    def get_model(self):
        return self.model

    get_fallback_model = get_model


def hotel_state():
    state = HotelState(query=HOTEL, category="hotel", planned_sources=["Booking"],
                       criteria={"booking_list": CRITERIA})
    state.start_source("Booking")
    return state


def ready_airports(prompt):
    return dict(status="ready", flight_request=SimpleNamespace(original_prompt=prompt),
                departure={"airports": [{"iata_code": "SAW"}]},
                arrival={"airports": [{"iata_code": "FRA"}]})


class BaselineTests(unittest.TestCase):
    def test_exact_checkpoint_files(self):
        root = Path(__file__).resolve().parents[1]
        manifest = json.loads((root / "flight_checkpoint.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["commit"], "d3563742734b29af3cb82b3687ba38e9420cdcc9")
        self.assertEqual(len(manifest["files"]), 5)
        for path, ref in manifest["files"].items():
            with self.subTest(path=path):
                self.assertEqual(sha256((root / path).read_bytes()).hexdigest(), ref["sha256"])

    def test_compatibility_and_permissions(self):
        self.assertIs(JarvisAgent, agent.JarvisAgent)
        self.assertIs(BrowserManager, browser.BrowserManager)
        self.assertIs(shared_policy.evaluate_tool_call, policy.evaluate_tool_call)
        self.assertIs(shared_policy.SecurityAction, policy.SecurityAction)
        self.assertFalse(hasattr(BrowserManager, "booking_tabs"))
        self.assertFalse(hasattr(ComparisonState, "list_hotel_offers"))

    def test_routing(self):
        for prompt in (FLIGHT, *SITES, *SITES.values(), "SAW", "FRA", "saw-fra", "Pegasus'ta tekrar ara"):
            with self.subTest(prompt=prompt):
                self.assertEqual(route(prompt, Workflow.HOTEL), Workflow.FLIGHT)
        for prompt in (HOTEL, RESULTS, FOLLOW, "İki oteli ayrı sekmelerde aç", "Enuygun'da otel ara", "Agoda"):
            self.assertEqual(route(prompt), Workflow.HOTEL, prompt)
        for mode in Workflow:
            self.assertEqual(route("devam", mode), mode)
            self.assertEqual(route("fark etmez", mode), mode)
        self.assertEqual(route("Chrome'u aç", Workflow.HOTEL), Workflow.FLIGHT)

    def test_flight_cards_at_all_four_sites(self):
        for site, url in SITES.items():
            with self.subTest(site=site):
                manager = BrowserManager()
                jarvis = JarvisAgent(FakeLLM(), [], observation_store=manager.observations, browser_manager=manager)
                state = ComparisonState(query=FLIGHT, category="flight", planned_sources=[site], list_flight_offers=True)
                jarvis.current_comparison_state = state
                state.start_source(site)
                progress = ResearchState(query=FLIGHT, allowed_domains=get_source_domain(site))
                progress.register_source(urlsplit(url).hostname)
                jarvis.research_controller = ResearchController(progress)
                for wrong_url, text in [(url, "Yükleniyor..."), (RESULTS, FLIGHT_PAGE), (url, PAGE)]:
                    manager.observations.capture(wrong_url, text)
                    self.assertFalse(jarvis._finish_source_when_flights_are_listed())
                if site == "Ucuzabilet":
                    manager.observations.capture("https://www.ucuzabilet.com/", FLIGHT_PAGE)
                    self.assertFalse(jarvis._finish_source_when_flights_are_listed())
                listing = manager.observations.capture(url, FLIGHT_PAGE)
                self.assertTrue(jarvis._finish_source_when_flights_are_listed())
                self.assertEqual(state.get_source_state(site).flight_listing_observation_id, listing.observation_id)
                self.assertTrue(state.is_ready_to_return())


class BookingTests(unittest.IsolatedAsyncioTestCase):
    def test_listing_needs_matching_evidence(self):
        observations = ObservationStore()
        state = hotel_state()
        self.assertFalse(state.complete_source("Booking", SourceStatus.COMPLETED))
        for url, page in (
            (RESULTS.replace("www.booking.com", "www.booking.com.example.org"), PAGE),
            (RESULTS.replace("searchresults", "hotel"), PAGE),
            (RESULTS.replace("01-17", "01-18"), PAGE),
            (RESULTS.replace("adults=2", "adults=1"), PAGE),
            (RESULTS.replace("rooms=1", "rooms=2"), PAGE),
            (RESULTS + "&no_rooms=1", PAGE),
            (RESULTS + "&group_children=1", PAGE),
            (RESULTS, PAGE.replace("Viyana", "Prag")),
            (RESULTS, '- heading "Viyana: 3 tesis"'),
        ):
            observations.capture(url, page)
            self.assertFalse(finish_if_listed(state, observations))
        observations.capture(RESULTS, PAGE)
        observations.invalidate_current()
        self.assertFalse(finish_if_listed(state, observations))
        ref = observations.capture(RESULTS, PAGE)
        self.assertTrue(finish_if_listed(state, observations))
        self.assertTrue(state.is_ready_to_return())
        self.assertEqual(state.get_source_state("Booking").hotel_listing_observation_id, ref.observation_id)

    def test_price_view_and_full_evidence(self):
        manager = HotelBrowserManager()
        obs = manager.observations.capture(RESULTS, PAGE)
        text = manager._format_observation(obs, "otel fiyatları")
        for price in ("5500", "6700", "7200"):
            self.assertIn(f"vergi dahil toplam {price} TL", text)
        self.assertNotIn("/hotel/at/", text)
        self.assertEqual(manager.observations.require_current(obs.observation_id).page_text, PAGE)
        self.assertIn("/hotel/at/", manager._format_observation(obs, mode="full"))
        self.assertEqual(booking_price_rows(card("Test", "e5", "5.000", "bilinmiyor")), "")
        self.assertEqual(requested_count(FOLLOW), 2)

    async def test_invalid_criteria_and_extra_filters(self):
        for values in [{}, {**CRITERIA, "group_adults": True}, {**CRITERIA, "checkout": CRITERIA["checkin"]}]:
            llm = FakeLLM(AIMessage(content=json.dumps(values)))
            self.assertIsNone(await plan_listing(HOTEL, llm, {}))
        for extra in (" 5000 TL", " karşılaştır", " rezervasyon yap", " 1 çocuk"):
            self.assertIsNone(await plan_listing(HOTEL + extra, None, {}))

    async def test_list_does_not_invalidate_and_parse_mcp_tabs(self):
        b = HotelBrowserManager()
        obs = b.observations.capture(RESULTS, PAGE)
        content = (f"### Open tabs\n- 0: (current) [Results]({RESULTS})\n"
                   "- 1: [Alfa](https://www.booking.com/hotel/at/Alfa.en-gb.html?x=1)")
        reply = CallToolResult(content=[TextContent(type="text", text=content)])
        b.session = SimpleNamespace(call_tool=AsyncMock(return_value=reply))
        req = SimpleNamespace(name="browser_tabs", args={"action": "list"})
        await b._track_browser_action(req, AsyncMock(return_value=reply))
        self.assertEqual(b.observations.current_observation_id, obs.observation_id)
        tabs = await b.booking_tabs()
        self.assertEqual(tabs, {0: None, 1: "/hotel/at/Alfa"})
        self.assertEqual(tabs[1], booking_hotel_key("https://www.booking.com/hotel/at/Alfa.tr.html"))
        self.assertIsNone(booking_hotel_key("https://example.com/hotel/at/Alfa.tr.html"))
        req.args["action"] = "select"
        await b._track_browser_action(req, AsyncMock(return_value=reply))
        self.assertIsNone(b.observations.current_observation_id)

    async def test_budget_duplicates_and_hard_limit(self):
        manager = HotelBrowserManager()
        manager.observations.capture(RESULTS, PAGE)
        tabs = BookingTabs(manager)
        opened = {0: None}
        manager.booking_tabs = AsyncMock(side_effect=lambda: dict(opened))
        tabs.begin("task", 2)
        ctx = SimpleNamespace(task_id="task", user_message=FOLLOW)
        request = SimpleNamespace(runtime=SimpleNamespace(context=ctx))

        async def click(req):
            target = req.tool_call["args"]["target"]
            opened[len(opened)] = "/hotel/at/" + {"e1": "Alfa", "e2": "Beta"}[target]
            return ToolMessage(content="ok", tool_call_id="c")

        async def attempt(ref, ctrl=True):
            args = {"target": ref, "modifiers": ["Control"] if ctrl else []}
            request.tool_call = dict(name="browser_click", args=args, id="c")
            return (await tabs.guard(request, click)).content

        self.assertIn("bütçe dışında", await attempt("e3"))
        self.assertIn("Ctrl", await attempt("e1", False))
        self.assertIn("doğrulandı", await attempt("e1"))
        self.assertIn("zaten açık", await attempt("e1"))
        self.assertIn("otel sayısı 1", await tabs.finish("task", "2 otel açtım"))
        self.assertIn("doğrulandı", await attempt("e2"))
        self.assertIn("Hedefe ulaşıldı", await attempt("e3"))
        self.assertEqual(len(opened), 3)
        tabs.discard("task")
        self.assertEqual(tabs._hotel_plans, {})

    async def test_missing_or_unreadable_tabs(self):
        manager = HotelBrowserManager()
        tabs = BookingTabs(manager)
        with self.assertRaises(ValueError):
            tabs.begin("a", 2)
        manager.observations.capture(RESULTS, PAGE)
        tabs.begin("a", 2)
        self.assertIn("doğrulayamıyorum", await tabs.finish("a", "İki otel açıldı."))


class GraphTests(unittest.IsolatedAsyncioTestCase):
    async def test_listing_then_two_verified_tabs_in_the_same_graph(self):
        llm = FakeLLM(
            AIMessage(content=json.dumps(CRITERIA)),
            tool_request("research_start_source", "t1", source="Booking"),
            tool_request("browser_snapshot", "t2"),
            tool_request("browser_click", "t3", target="e1", modifiers=["Control"]),
            tool_request("browser_click", "t4", target="e2", modifiers=["Control"]),
            AIMessage(content="Alfa ve Beta açıldı."),
        )
        manager = HotelBrowserManager()
        actual = {0: None}
        manager.booking_tabs = AsyncMock(side_effect=lambda: dict(actual))

        @tool
        async def browser_snapshot() -> str:
            """Read a fixed sample Booking results page."""
            observation = manager.observations.capture(RESULTS, PAGE)
            return manager._format_observation(observation, "otel fiyatları")

        @tool
        async def browser_click(target: str, modifiers: list[str]) -> str:
            """Open a sample detail tab."""
            self.assertIn("Control", modifiers)
            actual[len(actual)] = "/hotel/at/" + {"e1": "Alfa", "e2": "Beta"}[target]
            return "ok"

        hotel = HotelAgent(llm, [browser_snapshot, browser_click],
                           observation_store=manager.observations, browser_manager=manager)
        manager.set_research_controller_getter(hotel.get_active_research_controller)
        response = await hotel.run(HOTEL, interactive=False)
        self.assertIn("listeledim", response)
        self.assertEqual(llm.model.i, 3, "The listing must stop immediately after a matching snapshot")
        self.assertTrue(hotel.state.is_ready_to_return())
        self.assertIsNone(hotel.get_active_research_controller())
        self.assertEqual(actual, {0: None})
        response = await hotel.run(FOLLOW, interactive=False)
        self.assertIn("Alfa", response)
        self.assertIn("Beta", response)
        self.assertEqual(actual, {0: None, 1: "/hotel/at/Alfa", 2: "/hotel/at/Beta"})
        self.assertFalse(hotel.tabs._hotel_plans)

    async def test_incomplete_booking_then_real_pegasus_agent(self):
        # Scripts replace only the LLM, PostgreSQL lookup and the remote MCP page.
        # Both request graphs, task guards, planners and checkpointers run normally.
        llm = FakeLLM(
            AIMessage(content=json.dumps(CRITERIA)),
            tool_request("research_start_source", "h1", source="Booking"),
            tool_request("browser_snapshot", "h2"),
            AIMessage(content=json.dumps(FLIGHT_CRITERIA)),
            tool_request("research_start_source", "f1", source="Pegasus"),
            tool_request("browser_snapshot", "f2"),
            AIMessage(content="Pegasus uçuşları listelendi."),
        )
        stopped = []

        class HotelBrowser(HotelBrowserManager):
            async def start(self):
                @tool
                async def browser_snapshot() -> str:
                    """Simulate a human verification interruption."""
                    self._waiting_for_human_verification = True
                    self.observations.capture(RESULTS, "Human verification")
                    return "BROWSER PAUSED"
                self.tools = [browser_snapshot]

            async def stop(self):
                stopped.append("hotel")
                await super().stop()

        class FlightBrowser(BrowserManager):
            async def start(self):
                @tool
                async def browser_snapshot() -> str:
                    """Show a simulated Pegasus results page."""
                    controller = self._get_research_controller()
                    controller.register_source("web.flypgs.com")
                    observation = self.observations.capture(SITES["Pegasus"], FLIGHT_PAGE)
                    return self._format_observation(observation, mode="full")
                self.tools = [browser_snapshot]

            async def stop(self):
                stopped.append("flight")
                await super().stop()

        def factory(workflow):
            return (FlightBrowser, JarvisAgent) if workflow == Workflow.FLIGHT else (HotelBrowser, HotelAgent)

        async with JarvisRouter(llm, factory=factory) as router:
            response = await router.run(HOTEL, interactive=False)
            self.assertIn("doğrulama", response)
            self.assertEqual(set(router.sessions), {Workflow.HOTEL})
            hotel = router.sessions[Workflow.HOTEL]
            self.assertTrue(hotel.agent._paused)
            self.assertFalse(hotel.agent.state.is_ready_to_return())
            prior = hotel.browser.observations.current_observation_id
            with patch("core.flight.agent.prepare_flight_request", side_effect=ready_airports) as airport:
                response = await router.run(FLIGHT, interactive=False)
                airport.assert_called_once_with(FLIGHT)
            self.assertEqual(response, "Pegasus uçuşları listelendi.")
            flight = router.sessions[Workflow.FLIGHT]
            self.assertIsNot(hotel.browser.observations, flight.browser.observations)
            self.assertNotEqual(hotel.agent.config["configurable"]["thread_id"], flight.agent.thread_id)
            self.assertEqual(hotel.browser.observations.current_observation_id, prior)
            self.assertTrue(hotel.agent._paused)
            self.assertFalse(flight.browser._waiting_for_human_verification)
            self.assertIsNone(flight.browser.observations.get(prior))
            state = flight.agent.current_comparison_state
            self.assertEqual(state.planned_sources, ["Pegasus"])
            self.assertTrue(state.is_ready_to_return())
            self.assertIsNotNone(state.get_source_state("Pegasus").flight_listing_observation_id)
            self.assertIsNone(flight.agent.research_controller.state.max_steps)
        self.assertEqual(stopped, ["flight", "hotel"])

    async def test_airport_choices_survive_an_intervening_hotel_request(self):
        from core.flight.flight_request import FlightRequest
        trip = FlightRequest(original_prompt=FLIGHT, departure_city="İstanbul", arrival_city="Frankfurt")
        def options(country, *codes):
            return dict(status="airport_choice_required", country_codes=[country],
                        airports=[dict(iata_code=c) for c in codes])
        lookup = dict(status="airport_choice_required", flight_request=trip,
                      departure=options("TR", "IST", "SAW"), arrival=options("DE", "FRA", "HHN"))

        class LocalBrowser(BrowserManager):
            async def start(self):
                self.tools = []

        def factory(workflow):
            return LocalBrowser, (JarvisAgent if workflow == Workflow.FLIGHT else HotelAgent)

        llm = FakeLLM(AIMessage(content="İstanbul için IST veya SAW?"))
        async with JarvisRouter(llm, factory=factory) as router:
            with patch("core.flight.agent.prepare_flight_request", return_value=lookup):
                self.assertIn("SAW", await router.run(FLIGHT, interactive=False))
            flight = router.sessions[Workflow.FLIGHT].agent
            self.assertIn("Booking", await router.run(FOLLOW, interactive=False))
            self.assertEqual(router.active, Workflow.HOTEL)
            self.assertIs(flight.pending_flight_request, lookup)
            self.assertIn("FRA", await router.run("saw", interactive=False))
            self.assertEqual(router.active, Workflow.FLIGHT)
            with patch("core.flight.agent.create_comparison_state", new_callable=AsyncMock) as setup:
                setup.return_value = SimpleNamespace(
                    source_selection=SimpleNamespace(needs_clarification=True, requested_count=1)
                )
                await router.run("fra", interactive=False)
                confirmed = setup.await_args.args[0]
                self.assertIn("Departure: SAW", confirmed)
                self.assertIn("Arrival: FRA", confirmed)
                self.assertIsNone(flight.pending_flight_request)
                self.assertEqual(trip.departure_airports, ["SAW"])
                self.assertEqual(trip.arrival_airports, ["FRA"])

    async def test_ctrl_click_prices_only_for_booking_results(self):
        manager = HotelBrowserManager()
        manager._last_snapshot_focus = "destination"
        manager._last_snapshot_mode = "interactive"
        request = SimpleNamespace(name="browser_click", args=dict(target="e1", modifiers=["Control"]))
        handler = AsyncMock(return_value=CallToolResult(content=[]))
        with patch.object(BrowserManager, "_capture_snapshot", new_callable=AsyncMock) as snapshot:
            snapshot.return_value = "ok"
            manager.observations.capture(RESULTS, PAGE)
            await manager._track_browser_action(request, handler)
            snapshot.assert_awaited_with("otel fiyatları", "focused", 0)
            manager.observations.capture("https://www.booking.com/", "home")
            await manager._track_browser_action(request, handler)
            snapshot.assert_awaited_with("destination", "interactive", 0)

    async def test_flight_hotel_flight_reuses_only_own_session(self):
        started, history = [], []

        class SessionBrowser(BrowserManager):
            async def start(self):
                started.append(self)
                self.tools = []

        class Echo:
            def __init__(self, llm, tools, *, observation_store, browser_manager):
                self.store = observation_store
                self.seen = []

            def get_active_research_controller(self):
                return None

            async def run(self, prompt, *, interactive):
                self.seen.append(prompt)
                history.append(list(self.seen))
                return prompt

        async with JarvisRouter(None, factory=lambda _: (SessionBrowser, Echo)) as router:
            for text in (FLIGHT, HOTEL, "devam", "SAW", "FRA"):
                self.assertEqual(await router.run(text), text)
            self.assertEqual(len(started), 2)
            self.assertEqual(history[2], [HOTEL, "devam"])
            self.assertEqual(history[-1], [FLIGHT, "SAW", "FRA"])

    async def test_failed_session_start_closes_partial_browser(self):
        closed = []

        class Broken(BrowserManager):
            async def start(self):
                raise RuntimeError("start failed")

            async def stop(self):
                closed.append(1)

        class Working(BrowserManager):
            async def start(self):
                self.tools = []

        def factory(workflow):
            return (Broken, None) if workflow == Workflow.HOTEL else (Working, JarvisAgent)

        async with JarvisRouter(FakeLLM(), factory=factory) as router:
            with patch.object(JarvisAgent, "run", new_callable=AsyncMock, return_value="uçuş"):
                await router.run(FLIGHT)
                flight = router.sessions[Workflow.FLIGHT]
                with self.assertRaisesRegex(HotelWorkflowError, "start failed"):
                    await router.run(HOTEL)
                self.assertNotIn(Workflow.HOTEL, router.sessions)
                self.assertEqual(await router.run("Pegasus"), "uçuş")
                self.assertIs(router.sessions[Workflow.FLIGHT], flight)
        self.assertEqual(closed, [1])


if __name__ == "__main__":
    unittest.main()
