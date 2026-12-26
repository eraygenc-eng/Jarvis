"""Keep one failed tool from stopping the whole assistant."""

from langchain.agents.middleware import wrap_model_call, wrap_tool_call
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langgraph.errors import GraphBubbleUp

from core.planning.task_runtime import TaskCancelledError


INTERRUPTED_TOOL_MESSAGE = (
    "This action was interrupted and has no recorded result. It may or may not "
    "have run. Check the current state before repeating it."
)


def _must_propagate(error: Exception) -> bool:
    # Moving the mouse to a corner is the user's emergency stop. The model must
    # not be able to continue after it. The name is compared because PyAutoGUI
    # cannot be imported without a screen.
    return (
        isinstance(error, (TaskCancelledError, GraphBubbleUp))
        or type(error).__name__ == "FailSafeException"
    )


@wrap_tool_call
async def tool_error_middleware(request, handler):
    """Tell the model that a tool failed instead of ending the request."""
    try:
        return await handler(request)
    except Exception as error:
        if _must_propagate(error):
            raise

        name = request.tool_call["name"]
        print(f"[ToolError] {name}: {type(error).__name__}: {error}")

        return ToolMessage(
            content=(
                f"TOOL FAILED: {type(error).__name__}: {error}\n"
                "The action did not complete normally. Correct the arguments or "
                "use another way. Do not claim that it succeeded."
            ),
            tool_call_id=request.tool_call["id"],
            name=name,
            status="error",
        )


def answer_interrupted_tool_calls(
    messages: list[BaseMessage],
) -> list[BaseMessage]:
    """Add a result for every tool call that a crash left unanswered.

    Model providers reject a conversation in which a tool call has no result,
    so one interrupted request would otherwise break all later ones.
    """
    answered = {
        message.tool_call_id
        for message in messages
        if isinstance(message, ToolMessage)
    }
    repaired = []
    waiting = []

    for message in messages:
        # Real results come first, directly after their call.
        if waiting and not isinstance(message, ToolMessage):
            repaired.extend(waiting)
            waiting = []

        repaired.append(message)

        if isinstance(message, AIMessage):
            waiting = [
                ToolMessage(
                    content=INTERRUPTED_TOOL_MESSAGE,
                    tool_call_id=call["id"],
                    name=call["name"],
                    status="error",
                )
                for call in message.tool_calls
                if call.get("id") and call["id"] not in answered
            ]

    return repaired + waiting


@wrap_model_call
async def interrupted_tool_call_middleware(request, handler):
    return await handler(
        request.override(messages=answer_interrupted_tool_calls(request.messages))
    )
