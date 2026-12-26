"""Choose a workflow before either agent sees the message or pending state."""
from contextlib import AsyncExitStack
from dataclasses import dataclass
from enum import Enum
import re
from urllib.parse import urlsplit

from core.conversation import is_cancel_request
from core.live.task import say
from core.research.task_classifier import is_flight_request, normalize_text


class Workflow(str, Enum):
    FLIGHT = "flight"
    HOTEL = "accommodation"


_FLIGHT = re.compile(r"\b(?:ucak|ucus|havayolu|airfare|airline|flight|pegasus|flypgs|ucuzabilet)\w*\b")
_HOTEL = re.compile(r"\b(?:otel|hotel|konaklama|accommodation|airbnb|agoda|limehome)\w*\b")
_URL = re.compile(r"https?://[^\s]+")
_AIRPORTS = re.compile(r"\b[A-Z]{3}\s*(?:-|–|—|→|->|/)\s*[A-Z]{3}\b", re.I)
_FOLLOW_UP = re.compile(
    r"\b(?:sekme\w*|gecelik|gece|oda\w*|tesis\w*|kahvalti\w*|konum\w*|yildiz\w*|"
    r"fiyat\w*|butce\w*|vergi\w*|yetiskin\w*|sonuc\w*|sayfa\w*|bunlar\w*|"
    r"bunlardan|onlardan|ikincisi\w*|ilki\w*|ucuz\w*|tab\w*|room\w*)\b"
)


def route(prompt: str, previous: Workflow = Workflow.FLIGHT) -> Workflow:
    text = normalize_text(prompt).replace("\u0307", "")
    hosts = set()
    for value in _URL.findall(text):
        try:
            hosts.add((urlsplit(value).hostname or "").removeprefix("www."))
        except ValueError:
            continue
    # A path such as web.flypgs.com/booking is not a Booking.com request.
    words = _URL.sub(" ", text)
    if (
        _FLIGHT.search(words)
        or is_flight_request(words)
        or hosts.intersection({"flypgs.com", "web.flypgs.com", "ucuzabilet.com"})
        or any(h == "google.com" and "/travel/flights" in text for h in hosts)
    ):
        return Workflow.FLIGHT
    if (
        _HOTEL.search(words)
        or re.search(r"\bbooking(?:\.com)?\b", words)
        or hosts.intersection({"booking.com", "agoda.com", "airbnb.com", "limehome.com"})
    ):
        return Workflow.HOTEL
    if (
        re.search(r"\b(?:enuygun|havalimani\w*|havaalani\w*|airport\w*|gidis|donus)\b", words)
        or "enuygun.com" in hosts
        or _AIRPORTS.search(words)
    ):
        return Workflow.FLIGHT

    # Keep short clarifications in their own conversation. General commands
    # use the original Jarvis entry point and its full set of tools.
    if previous == Workflow.HOTEL and not hosts:
        if is_cancel_request(prompt) or _FOLLOW_UP.search(words) or re.fullmatch(
            r"(?:devam(?: et)?|continue|evet|hayir|tamam|tekrar dene|fark etmez|"
            r"sen sec|geri don|bir daha dene|ayni tarihler|[1-9]\d*)[.!? ]*", words
        ):
            return Workflow.HOTEL
    return Workflow.FLIGHT


def components(workflow):
    # Lazy imports keep hotel-only dependencies out of flight-only sessions.
    if workflow == Workflow.HOTEL:
        from core.accommodation.agent import HotelAgent
        from core.accommodation.browser import HotelBrowserManager
        return HotelBrowserManager, HotelAgent
    from core.flight.agent import JarvisAgent
    from core.flight.browser import BrowserManager
    return BrowserManager, JarvisAgent


@dataclass
class Session:
    browser: object
    agent: object


class HotelWorkflowError(RuntimeError):
    """One hotel turn failed. Other browser sessions can remain open."""


class JarvisRouter:
    def __init__(self, llm, *, factory=components):
        self.llm = llm
        self.factory = factory
        self.active = Workflow.FLIGHT
        self.sessions = {}
        self._stack = AsyncExitStack()

    async def __aenter__(self):
        await self._stack.__aenter__()
        return self

    async def __aexit__(self, *exc_info):
        try:
            return await self._stack.__aexit__(*exc_info)
        finally:
            self.sessions.clear()
            self.active = Workflow.FLIGHT

    async def _open(self, which):
        Browser, Agent = self.factory(which)
        browser = Browser()
        # Start and close MCP context managers in one task, in reverse order.
        try:
            await browser.start()
            agent = Agent(
                self.llm, browser.get_tools(),
                observation_store=browser.observations, browser_manager=browser,
            )
            browser.set_research_controller_getter(agent.get_active_research_controller)
        except BaseException:
            await browser.stop()
            raise
        self._stack.push_async_callback(browser.stop)
        self.sessions[which] = Session(browser, agent)

    def waiting_for_user(self) -> bool:
        """True when the last answer was a question to the user."""
        session = self.sessions.get(self.active)
        return session is not None and session.agent.is_waiting_for_user()

    async def run(
        self, prompt: str, *, interactive: bool = True, workflow: Workflow | None = None,
    ) -> str:
        # A request that was changed while running stays with its own agent.
        which = workflow or route(prompt, self.active)
        try:
            if which not in self.sessions:
                say("Tarayıcıyı hazırlıyorum.")
                await self._open(which)
            current = self.sessions[which]
            self.active = which
            current.browser.reset_request_focus()
            print(f"[Router] {which.value}")
            return await current.agent.run(prompt, interactive=interactive)
        except Exception as exc:
            if which != Workflow.HOTEL:
                raise
            raise HotelWorkflowError(str(exc)) from exc
