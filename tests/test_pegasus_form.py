"""Pegasus form problems found in the live test on 26 December 2026."""
import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

from mcp.types import CallToolResult, TextContent

from core.flight.browser import BrowserManager, find_inner_button_ref, find_named_selector


URL = "https://web.flypgs.com/booking?language=tr"
PAGE = '''- generic [ref=f5e77]:
  - button "airport-switch" [ref=f5e83] [cursor=pointer]
  - button [ref=f5e87] [cursor=pointer]:
    - button "Nereye? Nereye?" [ref=f5e88]:
      - generic [ref=f5e89]: Nereye?
  - button [ref=f5e90]:
    - generic [ref=f5e91]:
      - button "BolPuan" [ref=f5e92]'''


def reply(text, error=False):
    return CallToolResult(content=[TextContent(type="text", text=text)], isError=error)


class PegasusFormTests(unittest.TestCase):
    def click(self, target, *replies):
        browser = BrowserManager()
        browser.observations.capture(URL, PAGE)
        sent = []
        answers = iter(replies)

        async def handler(request):
            sent.append(request.args["target"])
            return next(answers)

        request = SimpleNamespace(
            name="browser_click", args={"element": "Nereye", "target": target}
        )
        result = asyncio.run(browser._track_browser_action(request, handler))
        return sent, result

    def test_only_a_direct_inner_button_is_used(self):
        self.assertEqual(find_inner_button_ref(PAGE, "f5e87"), "f5e88")
        for ref in ("f5e83", "f5e88", "f5e90", "f5e8"):
            self.assertIsNone(find_inner_button_ref(PAGE, ref))

    def test_rejected_destination_wrapper_opens_with_the_inner_button(self):
        missing = reply("Error: Ref f5e87 not found in the current page snapshot.", True)
        sent, result = self.click("f5e87", missing, reply("ok"))
        self.assertEqual(sent, ["f5e87", "f5e88"])
        self.assertFalse(result.isError)

    def test_rejected_calendar_day_is_found_by_its_exact_name(self):
        page = '''- gridcell [ref=e1]:
  - button "15 Ocak 2027 Cuma" [ref=e2]:
- button "Ara" [ref=e3]
- button "Ara" [disabled] [ref=e4]
- button "15 Ocak 2027 Cuma, dönüş" [ref=e5]'''
        self.assertEqual(find_named_selector(page, "e2"), 'role=button[name="15 Ocak 2027 Cuma"s]')
        # Unnamed elements and names used twice are not guessed.
        for ref in ("e1", "e3", "e4", "e"):
            self.assertIsNone(find_named_selector(page, ref))

    def test_other_failures_and_successes_are_not_repeated(self):
        for target, answer in (
            ("f5e87", reply("ok")),
            ("f5e87", reply("Timeout 5000ms exceeded", True)),
            ("f5e90", reply("Ref f5e90 not found", True)),
        ):
            sent, result = self.click(target, answer)
            self.assertEqual(sent, [target])
            self.assertIs(result, answer)

    def test_navigation_waits_for_the_search_form(self):
        browser = BrowserManager()
        browser.session = SimpleNamespace(call_tool=AsyncMock(return_value=reply("ok")))
        request = SimpleNamespace(
            name="browser_navigate", args={"url": "https://www.flypgs.com/en"}
        )
        asyncio.run(browser._track_browser_action(request, AsyncMock(return_value=reply("ok"))))
        self.assertEqual(request.args["url"], URL)
        browser.session.call_tool.assert_awaited_once_with(
            "browser_wait_for", arguments={"text": "Nereden?"}
        )


if __name__ == "__main__":
    unittest.main()
