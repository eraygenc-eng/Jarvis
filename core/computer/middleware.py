"""Offer the computer tools only for requests about the computer."""
import re

from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.messages import SystemMessage, ToolMessage

from core.computer.tools import COMPUTER_TOOLS
from core.research.task_classifier import is_flight_request, normalize_text
from core.router import Workflow, route


_NAMES = {tool.name for tool in COMPUTER_TOOLS}
_CLIPBOARD = re.compile(r"\bpano(?!ram)|clipboard|kopyala|yapistir|\bcop(?:y|ied)|\bpaste")

COMPUTER_PROMPT = """

COMPUTER CONTROL

- For sound, music, computer information, windows, theme, settings pages, clipboard and files, use the direct tools (audio_, media_, computer_status, window_, theme_, settings_open, clipboard_, file_, folder_create, screen_lock, power_change). They are much faster and more reliable than screenshots, the mouse or shortcuts.
- Read clipboard_read only when the user asks for it in this request.
- Move, rename, delete, power and PowerShell calls show their own confirmation. Call the tool directly and do not ask first in text.
- Use powershell_run only when no other tool can do the job. Prefer commands that only read. Never use it to reach a file that a file tool refused, or to repeat something the user denied.
- Never read, open or change .env, password or key files in any way.
- Changing Wi-Fi and screen brightness is not supported. Say so instead of trying screenshots.
- Report the values that the tool returned.
"""


def _about_computer(context) -> bool:
    """Flight and hotel searches keep exactly the tools and prompt they had."""
    if context is None:
        return True
    message = context.user_message
    return not (
        context.research_active or is_flight_request(message) or route(message) == Workflow.HOTEL
    )


class ComputerMiddleware(AgentMiddleware):
    async def awrap_model_call(self, request, handler):
        if not _about_computer(request.runtime.context):
            return await handler(request.override(tools=[
                tool for tool in (request.tools or []) if getattr(tool, "name", None) not in _NAMES
            ]))
        before = request.system_message.text if request.system_message else ""
        return await handler(request.override(
            system_message=SystemMessage(content=before + COMPUTER_PROMPT)
        ))

    async def awrap_tool_call(self, request, handler):
        call = request.tool_call
        context = request.runtime.context
        reason = None
        if call["name"] in _NAMES and not _about_computer(context):
            reason = "This tool is not part of a flight or hotel search."
        elif call["name"] == "clipboard_read" and not (
            context is not None and _CLIPBOARD.search(normalize_text(context.user_message))
        ):
            reason = "The user did not ask for the clipboard in this request, so it was not read."
        if reason is None:
            return await handler(request)
        return ToolMessage(
            content=f"ACTION SKIPPED: {reason}", tool_call_id=call["id"], name=call["name"],
        )
