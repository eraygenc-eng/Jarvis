"""State of the task that is running now.

The agents reach it through a context variable. Without a live session (tests or
direct use of an agent) there is no current task and every helper does nothing.
"""
import asyncio
from contextvars import ContextVar
from dataclasses import dataclass, field
import time

from core.planning.task_runtime import TaskCancelledError


CURRENT: ContextVar["LiveTask | None"] = ContextVar("live_task", default=None)

# The same sentence is not repeated within this many seconds.
REPEAT_SECONDS = 25


@dataclass
class LiveTask:
    # What the user asked for, with later answers such as the airport included
    request: str
    emit: object = print
    # Asks the user a yes or no question and returns True only for yes
    confirm: object = None
    # The coding job of the session, which can outlive this task
    job: object = None
    # This request replaces one that the user changed while it was running
    restarted: bool = False

    # "work", "research" or "report"
    stage: str = "work"
    activity: str = "isteğini inceliyorum"
    # A started action that cannot be taken back
    running_action: str | None = None
    unfinished_action: str | None = None

    cancelled: bool = False
    restart_request: str | None = None
    # A change made while paused. It is applied when the user continues.
    changed_request: str | None = None
    # Instructions from the user that a restarted task must keep
    kept_notes: list[str] = field(default_factory=list)
    # Website changes that need the plan, which is not ready while paused
    deferred: list[tuple] = field(default_factory=list)
    finished: bool = False
    notes: list[str] = field(default_factory=list)
    notes_read: int = 0
    asking: bool = False
    # An action outside research was done, so starting over could repeat it
    acted: bool = False

    def __post_init__(self):
        self._stop = asyncio.Event()
        self._go = asyncio.Event()
        self._go.set()
        self._said: dict[str, float] = {}
        self.last_message_at = self.started_at = time.monotonic()

    # Messages

    def say(self, message: str) -> None:
        """Tell the user something, unless it was said a moment ago."""
        now = time.monotonic()
        if self.stopped or now - self._said.get(message, float("-inf")) < REPEAT_SECONDS:
            return
        self._said[message] = now
        self.last_message_at = now
        self.emit(message)

    def status(self) -> str:
        if self.paused:
            return f"Duraklattım. En son: {self.activity}. Sürdürmek için 'devam' yaz."
        return f"Şu an: {self.activity}."

    # Control

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    @property
    def paused(self) -> bool:
        return not self._go.is_set()

    def _halt(self) -> None:
        self.unfinished_action = self.running_action
        self._stop.set()
        self._go.set()

    def cancel(self) -> None:
        self.cancelled = True
        self.restart_request = None
        self._halt()

    def restart(self, request: str) -> None:
        if not self.cancelled:
            self.restart_request = request
            self._halt()

    def pause(self) -> None:
        if not self.stopped:
            self._go.clear()

    def resume(self) -> None:
        self._go.set()

    async def wait_until_stopped(self) -> None:
        await self._stop.wait()

    async def checkpoint(self) -> None:
        """Stop or wait here, before anything new is started."""
        await self._go.wait()
        if self.stopped:
            raise TaskCancelledError("The user stopped this task.")

    # Instructions added while the task runs

    def add_note(self, note: str) -> None:
        self.notes.append(note)

    def read_notes(self) -> list[str]:
        self.notes_read = len(self.notes)
        return list(self.notes)

    @property
    def unread_notes(self) -> list[str]:
        return self.notes[self.notes_read:]


def current() -> LiveTask | None:
    return CURRENT.get()


def say(message: str) -> None:
    task = CURRENT.get()
    if task is not None:
        task.say(message)


def set_stage(stage: str, activity: str | None = None, request: str | None = None) -> None:
    task = CURRENT.get()
    if task is None:
        return
    task.stage = stage
    if request:
        task.request = request
    if activity:
        task.activity = activity
        task.say(activity[0].upper() + activity[1:] + ".")


def stopped_by_user() -> bool:
    task = CURRENT.get()
    return task is not None and task.stopped


def with_notes(prompt: str) -> str:
    """Add the instructions that the user gave after the task started."""
    task = CURRENT.get()
    notes = task.read_notes() if task is not None else []
    if not notes:
        return prompt
    return prompt + "\n\nThe user added while the task was running:\n" + "\n".join(
        f"- {note}" for note in notes
    )


async def cancellable(work):
    """Wait for a model answer, but stop waiting as soon as the user cancels.

    Use it only for calls without side effects. Browser and desktop actions are
    never cut off in the middle.
    """
    task = CURRENT.get()
    if task is None:
        return await work

    try:
        await task.checkpoint()
    except BaseException:
        work.close()
        raise

    answer = asyncio.ensure_future(work)
    stop = asyncio.ensure_future(task.wait_until_stopped())
    try:
        await asyncio.wait({answer, stop}, return_when=asyncio.FIRST_COMPLETED)
        if task.stopped:
            raise TaskCancelledError("The user stopped this task.")
        return answer.result()
    finally:
        for future in (answer, stop):
            future.cancel()
        await asyncio.gather(answer, stop, return_exceptions=True)
