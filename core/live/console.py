"""Keyboard and screen. Only this module reads the keyboard."""
import asyncio
import contextlib
from datetime import datetime
from pathlib import Path
import sys


LOG_FOLDER = Path(__file__).resolve().parents[2] / "logs"
PROMPT = "You: "


def _prompt_session():
    """Return a prompt that messages cannot break, or None without a console."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return None
    try:
        from prompt_toolkit import PromptSession
        return PromptSession()
    except Exception as exc:
        print(f"[Console] Simple input is used: {type(exc).__name__}")
        return None


@contextlib.contextmanager
def open_console(debug: bool):
    """Yield (prompt session, emit). Technical lines go to a log file."""
    prompt = _prompt_session()

    if prompt is None:
        yield None, lambda message: print(f"Jarvis: {message}", flush=True)
        return

    from prompt_toolkit.patch_stdout import patch_stdout

    with patch_stdout():
        screen = sys.stdout

        def emit(message):
            screen.write(f"Jarvis: {message}\n")
            screen.flush()

        if debug:
            yield prompt, emit
            return

        LOG_FOLDER.mkdir(exist_ok=True)
        path = LOG_FOLDER / f"jarvis-{datetime.now():%Y%m%d-%H%M%S}.log"
        with (
            open(path, "a", encoding="utf-8", errors="replace", buffering=1) as log,
            contextlib.redirect_stdout(log), contextlib.redirect_stderr(log),
        ):
            yield prompt, emit


async def read_lines(prompt, session) -> None:
    """Pass every line to the session until the user leaves."""
    try:
        while not session.closing:
            try:
                if prompt is not None:
                    line = await prompt.prompt_async(PROMPT)
                else:
                    # Piped input has no user who can react, so keep it in order.
                    await session.wait_until_input_needed()
                    line = await asyncio.to_thread(input, PROMPT)
            except KeyboardInterrupt:
                # Ctrl+C stops the task first and leaves Jarvis the second time.
                if session.current is None or session.current.stopped:
                    return
                line = "iptal"
            except EOFError:
                return
            session.handle_line(line)
    finally:
        session.close()
