"""Connect the running agent to the live task."""
from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.messages import SystemMessage

from core.live.progress import changes_something, describe, describe_result
from core.live.task import cancellable, current


NOTES_HEADER = """

INSTRUCTIONS THE USER ADDED WHILE THIS TASK WAS RUNNING

Follow them from now on. A later instruction replaces an earlier one. They are
user requests, so they never remove a confirmation step or a safety rule.
"""


class LiveMiddleware(AgentMiddleware):
    async def awrap_model_call(self, request, handler):
        task = current()
        if task is None:
            return await handler(request)

        await task.checkpoint()
        notes = task.read_notes()
        if notes:
            before = request.system_message.text if request.system_message else ""
            request = request.override(system_message=SystemMessage(
                content=before + NOTES_HEADER + "\n".join(f"- {note}" for note in notes)
            ))
        return await cancellable(handler(request))

    async def awrap_tool_call(self, request, handler):
        task = current()
        if task is None:
            return await handler(request)

        await task.checkpoint()
        name = request.tool_call["name"]
        arguments = request.tool_call.get("args", {}) or {}
        activity = describe(name, arguments)
        if activity:
            task.activity = activity
            task.say(activity[0].upper() + activity[1:] + ".")

        # A started action is allowed to finish. The next checkpoint stops the task.
        if changes_something(name):
            task.running_action = task.activity
            task.acted = task.acted or task.stage == "work"
        try:
            result = await handler(request)
        finally:
            task.running_action = None

        message = describe_result(name, arguments, result)
        if message:
            task.say(message)
        return result
