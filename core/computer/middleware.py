"""Offer the computer tools only for requests about the computer."""
import re

from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.messages import SystemMessage, ToolMessage

from core.computer.tools import COMPUTER_TOOLS
from core.live.task import current
from core.research.task_classifier import is_flight_request, normalize_text
from core.router import Workflow, route


_NAMES = {tool.name for tool in COMPUTER_TOOLS}
_CLIPBOARD = re.compile(r"\bpano(?!ram)|clipboard|kopyala|yapistir|\bcop(?:y|ied)|\bpaste")

COMPUTER_PROMPT = """

COMPUTER CONTROL

- For sound, music, computer information, windows, theme, settings pages, clipboard and files, use the direct tools (audio_, media_, computer_status, window_, theme_, settings_open, clipboard_, file_, folder_create, screen_lock, power_change). They are much faster and more reliable than screenshots, the mouse or shortcuts.
- To reach something in an open application, first use desktop_click_elements or desktop_list_elements. If the names are not available, use the search of the application itself, for example Ctrl+K in Discord to find a server, channel or person. Use desktop_inspect_screen last.
- Before you type into such a search and before you press Enter, be sure that the search box is open. Otherwise the text could be sent as a message. Look once with desktop_inspect_screen if you are not sure.
- After switching, window_list shows the new window title, which often confirms the result without a screenshot.
- Never move the mouse over icons one by one to read their names.
- Give desktop_inspect_screen one exact goal. It returns only what the goal needs.
- To draw in Paint, open it, select the pencil and the color by name with desktop_click_elements, then use window_draw once for every object. Never create the picture with PowerShell instead.
- To delete a drawing or start again, use window_clear_drawing. Never use Ctrl+A, Delete or Ctrl+N for that. Draw again only if it succeeded.
- Shortcuts and keys go to the window in front. After the user typed a request, that is the window of Jarvis itself. Bring the right window to the front with window_change first.
- Say that something was done only when a tool result shows it. If a step failed or could not be checked, say exactly that.
- Read clipboard_read only when the user asks for it in this request.
- Move, rename, delete, power and PowerShell calls show their own confirmation. Call the tool directly and do not ask first in text.
- Use powershell_run only when no other tool can do the job. Prefer commands that only read. Never use it to reach a file that a file tool refused, or to repeat something the user denied.
- Never read, open or change .env, password or key files in any way.
- Changing Wi-Fi and screen brightness is not supported. Say so instead of trying screenshots.
- Report the values that the tool returned.

CODING TASKS

- Write small programs yourself, at once and without asking anyone: a simple game such as Snake, one page or one script, a short function, an explanation or a small fix. Never use coding_delegate for these.
- Use coding_delegate for real projects: several files that belong together, a login or database, changes in an existing project folder, or long debugging. Also use it when the user asks for ChatGPT, Codex or Claude by name.
- The user's own words decide. "Do it yourself" means no coding_delegate, also for a large task.
- When the user wants code in an online editor, open one that needs no account and write the program yourself. Put the whole program into the clipboard with clipboard_write, click into the code area, press Control+A and then Control+V with browser_press_key. Do not type code with browser_type, because editors add brackets and spaces. Then run it and check the page before you say that it works.
- If your own small program still fails after two corrections, say so and offer to hand it over.
- coding_delegate shows its own confirmation. Call it directly and do not ask first in text.
- When coding_delegate returns "started", the code is not written yet. Never say that it is finished. End your answer and do not check the folder.
- When you talk about finished code of coding_delegate, say who wrote it and what was not tested. After a failure, do not start it again without being asked.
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
        changes = {}
        task = current()
        job = task.job if task is not None else None
        if job is not None and job.running:
            # Hidden, so the user is not asked to allow something that cannot start
            changes["tools"] = [
                tool for tool in (request.tools or [])
                if getattr(tool, "name", None) != "coding_delegate"
            ]
        return await handler(request.override(
            system_message=SystemMessage(
                content=before + COMPUTER_PROMPT + (job.prompt() if job is not None else "")
            ), **changes,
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
