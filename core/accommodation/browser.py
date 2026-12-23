"""Per-session Booking behavior on top of the unchanged MCP transport."""
import asyncio
from contextvars import ContextVar
import re

from core.tools.browser import BrowserManager

from .booking import booking_hotel_key, booking_price_rows, is_results_url


class HotelBrowserManager(BrowserManager):
    def __init__(self, *, headless: bool = False):
        super().__init__(headless=headless)
        # Concurrent tool calls must not change one another's snapshot mode.
        self._booking_action = ContextVar("booking_action", default=None)

    def get_tools(self):
        return [t for t in super().get_tools() if not t.name.startswith("ucuzabilet_")]

    def _on_results(self):
        oid = self.observations.current_observation_id
        obs = self.observations.get(oid) if oid else None
        return obs is not None and is_results_url(obs.page_url)

    async def _track_browser_action(self, request, handler):
        args = getattr(request, "args", {})
        action = None
        if request.name == "browser_tabs" and args.get("action") == "list":
            action = "list"
        elif request.name == "browser_click" and "Control" in (args.get("modifiers") or []):
            action = "click"

        token = self._booking_action.set(action)
        try:
            return await super()._track_browser_action(request, handler)
        finally:
            self._booking_action.reset(token)

    def _browser_action_may_change_page(self, tool_name):
        # The transport calls this under its session lock, before invalidation.
        if not self._waiting_for_human_verification and self._on_results():
            if tool_name == "browser_tabs" and self._booking_action.get() == "list":
                return False
            if tool_name == "browser_click" and self._booking_action.get() == "click":
                self._booking_action.set("hotel_click")
        return super()._browser_action_may_change_page(tool_name)

    async def _capture_snapshot(self, focus=None, mode="focused", auto_interruption_depth=0):
        if self._booking_action.get() == "hotel_click":
            focus, mode = "otel fiyatları", "focused"
        return await super()._capture_snapshot(focus, mode, auto_interruption_depth)

    def _format_observation(self, observation, focus=None, mode="focused"):
        page_url, text = observation.page_url, observation.page_text
        if (
            mode != "focused"
            or not focus
            or not is_results_url(page_url)
            or not re.search(r"fiyat|ücret|toplam|bütçe|price|\bTL\b", focus, re.I)
            or self._detect_page_interruption(f"{page_url}\n{text}")[0] is not None
        ):
            return super()._format_observation(observation, focus, mode)
        model_page_text = booking_price_rows(text)
        if not model_page_text:
            return super()._format_observation(observation, focus, mode)
        return (
            f"Observation ID: {observation.observation_id}\n"
            f"Captured at: {observation.captured_at.isoformat()}\n"
            f"- Page URL: {page_url}\n"
            "Snapshot mode: focused\n"
            "This records page content, not a verified offer.\n"
            "The complete snapshot remains stored as evidence."
            "\n\n"
            "### Snapshot\n"
            "```yaml\n"
            f"{model_page_text}\n"
            "```"
        )

    async def booking_tabs(self):
        if self.session is None:
            return None

        try:
            async with self._action_lock:
                reply = await asyncio.wait_for(
                    self.session.call_tool(
                        "browser_tabs",
                        arguments={"action": "list"}
                    ),
                    timeout=3
                )

            if reply.isError:
                return None

            tabs = {}

            for block in reply.content:
                if block.type != "text":
                    continue

                for line in block.text.splitlines():
                    line = line.strip()

                    if not re.match(r"-\s*\d+:", line):
                        continue

                    row = re.fullmatch(
                        r"-\s*(\d+):\s*(?:\(current\)\s*)?\[.*\]\s*\((\S+)\)",
                        line
                    )

                    if not row:
                        return None

                    tabs[int(row[1])] = booking_hotel_key(row[2])

            return tabs or None

        except Exception as exc:
            print(
                f"[HotelTabs] Sekme listesi okunamadı "
                f"({type(exc).__name__})"
            )
            return None
