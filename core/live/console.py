"""Keyboard and screen. Only this module reads the keyboard."""
import asyncio
import contextlib
from datetime import datetime
from pathlib import Path
import sys
import time


LOG_FOLDER = Path(__file__).resolve().parents[2] / "logs"
PROMPT = "You: "
REFRESH_SECONDS = 0.5

# state: (color, title, text before the cursor, grey hint)
_VIEWS = {
    "ready": ("ansigreen", "SIRA SENDE", PROMPT, "yeni bir istek yaz"),
    "working": ("ansiyellow", "JARVIS ÇALIŞIYOR", "  Araya yaz > ",
                "iptal, bekle, ne durumdasın veya bir değişiklik"),
    "paused": ("ansicyan", "DURAKLATILDI", "  Araya yaz > ", "sürdürmek için devam, bitirmek için iptal"),
    "stopping": ("ansiyellow", "DURDURULUYOR", "  Araya yaz > ", "başlamış adımın bitmesini bekliyorum"),
    "confirm": ("ansired", "ONAYIN GEREKİYOR", "  evet / hayır > ", ""),
}


def input_line(session, columns: int = 80, finished: bool = False) -> list[tuple[str, str]]:
    """Show above the cursor whose turn it is."""
    # A sent line stays on the screen, so it keeps the short form.
    if finished:
        return [("", PROMPT)]

    state = session.state
    color, title, before, _ = _VIEWS[state]
    task = session.current
    now = time.monotonic()
    if state == "ready" and session.waiting_for_answer:
        title += ": Jarvis cevabını bekliyor"
    elif state == "working" and task is not None:
        title += f" ({int(now - task.started_at)} sn): {task.activity}"
    job = getattr(session, "job", None)
    if job is not None and job.running:
        title += f" | {job.name} kod yazıyor ({int(job.seconds)} sn)"
    dot = "○" if state == "working" and int(now / REFRESH_SECONDS) % 2 else "●"
    # A wrapped title would leave broken lines on the screen
    title = f"{dot} {title}"[:max(10, columns - 1)]
    return [(f"{color} bold", title), ("", "\n"), (color, before)]


def input_hint(session) -> list[tuple[str, str]]:
    return [("ansibrightblack", _VIEWS[session.state][3])]


async def _read_line(prompt, session) -> str:
    def line():
        app = prompt.app
        return input_line(session, app.output.get_size().columns, app.is_done)

    # The view also changes while the user is typing, and the text is kept.
    return await prompt.prompt_async(
        line, placeholder=lambda: input_hint(session), refresh_interval=REFRESH_SECONDS,
    )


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
                    line = await _read_line(prompt, session)
                else:
                    # Piped input has no user who can react, so keep it in order.
                    await session.wait_until_input_needed()
                    line = await asyncio.to_thread(input, PROMPT)
            except KeyboardInterrupt:
                # Ctrl+C stops the task first and leaves Jarvis the second time.
                if session.current is None or session.current.stopped:
                    if not session.job.running:
                        return
                    line = "exit"
                else:
                    line = "iptal"
            except EOFError:
                return
            session.handle_line(line)
    finally:
        session.close()
