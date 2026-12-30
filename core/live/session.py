"""Run one task at a time while still listening to the user.

work() must run in the task that opened the router, because the browser
connection can only be closed by the task that opened it. Lines from the user
arrive through handle_line() in another task of the same event loop.
"""
import asyncio
from collections import deque
from dataclasses import dataclass
import sys
import time
import traceback

from core.live.background import CodingJob, job_command
from core.live.commands import Command, interpret_with_model, parse_command, plain, split_resume
from core.live.task import CURRENT, LiveTask
from core.router import HotelWorkflowError, Workflow


HEARTBEAT_SECONDS = 10
# Planning ends within this time, then the website list can change.
PLANNING_TIMEOUT = 40
INTERPRET_TIMEOUT = 25
# An answer sent this fast was typed before the question could be read.
MIN_ANSWER_SECONDS = 0.7

YES = {"y", "yes", "e", "evet"}
NO = {"", "n", "no", "h", "hayir"}


@dataclass
class Request:
    text: str
    restarted: bool = False
    workflow: Workflow | None = None
    # Taken over from the task that this request replaces
    notes: tuple = ()
    deferred: tuple = ()


def show_arguments(arguments) -> str:
    """Show exactly what will run, line by line and without hidden characters."""
    if not isinstance(arguments, dict):
        return str(arguments)
    lines = []
    for name, value in arguments.items():
        text = "".join(
            char if char == "\n" or char.isprintable() else f"<U+{ord(char):04X}>"
            for char in str(value).replace("\r\n", "\n").replace("\t", "    ")
        )
        lines.append(f"{name}: " + text.replace("\n", "\n      "))
    return "\n    ".join(lines)


class LiveSession:
    def __init__(self, router, llm, emit, *, heartbeat=HEARTBEAT_SECONDS):
        self.router = router
        self.llm = llm
        self.emit = emit
        self.heartbeat = heartbeat
        self.current: LiveTask | None = None
        self.queue: deque[Request] = deque()
        # The last answer was a question, so queued tasks must not answer it
        self.waiting_for_answer = False
        self.closing = False
        self._wake = asyncio.Event()
        self._idle = asyncio.Event()
        self._idle.set()
        self._question: asyncio.Future | None = None
        self._question_at = 0.0
        self._confirm_lock = asyncio.Lock()
        self._interpret_lock = asyncio.Lock()
        self._background: set[asyncio.Task] = set()
        self.job = CodingJob(self.emit, self._wait_for_no_question)
        self._exit_warned = False

    # User input

    def handle_line(self, line: str) -> None:
        text = line.strip()

        leaving = plain(text) == "exit"
        warned, self._exit_warned = self._exit_warned, leaving and self.job.running
        if self._exit_warned and not warned:
            self.emit(
                f"{self.job.name} hâlâ kod yazıyor. Çıkarsan o iş de durur ve yarım kalır. "
                "Yine de çıkmak için tekrar 'exit' yaz."
            )
        elif leaving:
            self.close()
        elif self.job.running and (command := job_command(text)):
            if command == "cancel":
                self.emit("Kod görevini durduruyorum.")
                self.job.cancel()
            else:
                self.emit(self.job.status())
        elif self._question is not None:
            self._answer(text)
        elif not text:
            return
        elif self.current is None or self.current.stopped:
            if self.current is not None and parse_command(text) == Command("cancel"):
                # The user wants the replacement to stop as well
                self.current.cancel()
                self.emit("Tamam, onu da iptal ettim.")
                return
            if self.current is None and self.job.running and self._answer_about_job(text):
                return
            self.submit(text)
        else:
            self._control(text, self.current)

    def _answer_about_job(self, text: str) -> bool:
        """Only the coding job runs, so "iptal" and "ne durumdasın" need an answer."""
        command = parse_command(text)
        # An open question, such as the airport, can be cancelled by the agent
        if command == Command("cancel") and not (self.waiting_for_answer or self.queue):
            self.emit("Şu an önümde başka iş yok. " + self.job.status())
        elif command == Command("status"):
            self.emit(self.job.status())
        else:
            return False
        return True

    async def _wait_for_no_question(self) -> None:
        while self._question is not None and not self.closing:
            await asyncio.sleep(0.1)

    def submit(self, text: str) -> None:
        """Start a request now. It also answers a question that is still open."""
        request = Request(text)
        if self.waiting_for_answer:
            self.queue.appendleft(request)
        else:
            self.queue.append(request)
        self.waiting_for_answer = False
        self._idle.clear()
        self._wake.set()

    def close(self) -> None:
        self.closing = True
        self.queue.clear()
        if self.current is not None:
            self.emit("Görevi durduruyorum.")
            self._stop_current()
        self._wake.set()

    @property
    def state(self) -> str:
        """What the input line shows: ready, working, paused, stopping or confirm."""
        if self._question is not None:
            return "confirm"
        if self.current is None:
            # A queued task starts at once, unless Jarvis waits for an answer first
            starting = self.queue and (not self.waiting_for_answer or self.queue[0].restarted)
            return "working" if starting else "ready"
        if self.current.stopped:
            return "stopping"
        return "paused" if self.current.paused else "working"

    async def wait_until_input_needed(self) -> None:
        """Wait until nothing runs or a confirmation is open."""
        while not self._idle.is_set() and self._question is None:
            await asyncio.sleep(0.02)

    # Commands for the running task

    def _control(self, text: str, task: LiveTask) -> None:
        command = parse_command(text)
        if command is not None and command.kind != "sources":
            self._apply(command, text, task)
            return

        # "1 kişi yap ve devam et" changes the task first and continues after it.
        text, resume = split_resume(text)
        if resume:
            command = parse_command(text)
            if command is not None and command.kind != "sources":
                # "dur devam et" says two opposite things
                self._apply(Command("unclear"), text, task)
                return

        # Clear website changes are quick, but they keep their place in the order.
        if command is None:
            self.emit("Mesajını aldım, bakıyorum.")
        self._start_interpreting(text, task, command, resume)

    def _start_interpreting(self, text, task, command, resume=False) -> None:
        job = asyncio.ensure_future(self._interpret(text, task, command, resume))
        self._background.add(job)
        job.add_done_callback(self._background.discard)

    async def _interpret(
        self, text: str, task: LiveTask, command: Command | None, resume: bool = False,
    ) -> None:
        async with self._interpret_lock:
            if task.cancelled:
                return
            # An earlier message may have replaced the task meanwhile.
            if task.restart_request is not None:
                task = await self._replacement_of(task)
                if task is None:
                    self.submit(text)
                    return
            if command is None:
                command = await self._ask_model(text, task)
            if command.kind == "sources" and not task.finished:
                await self._change_sources(command, text, task, resume)
            elif not (task.cancelled or self.closing):
                self._apply(command, text, task)

            # An unclear message must not start a paused task again.
            if resume and command.kind not in {"unclear", "pause", "cancel"}:
                self._resume(task)

    def _resume(self, task: LiveTask) -> None:
        """Continue a paused task with everything that changed meanwhile."""
        if task.stopped or task.finished or not task.paused:
            return
        if task.changed_request is not None:
            self.emit(f"Yeni bilgiyle devam ediyorum: \"{task.changed_request}\"")
            self._restart(task.changed_request, task)
            return
        self.emit("Devam ediyorum.")
        task.resume()
        for command, text in task.deferred:
            self._start_interpreting(text, task, command)
        task.deferred.clear()

    async def _replacement_of(self, task: LiveTask) -> LiveTask | None:
        while self.current is task or any(r.restarted for r in self.queue):
            await asyncio.sleep(0.05)
        return self.current

    async def _ask_model(self, text: str, task: LiveTask) -> Command:
        try:
            return await asyncio.wait_for(
                interpret_with_model(text, task, self._planned_sources(task), self.llm),
                INTERPRET_TIMEOUT,
            )
        except Exception as exc:
            print(f"[Live] Message could not be interpreted: {type(exc).__name__}: {exc}")
            return Command("unclear")

    def _apply(self, command: Command, text: str, task: LiveTask) -> None:
        kind = command.kind

        if kind == "cancel":
            self._cancel()
        elif kind == "status":
            self.emit(task.status() if not task.finished else "Görev az önce bitti.")
            if self.job.running:
                self.emit(self.job.status())
        elif kind == "unclear":
            self.emit(
                f"Şunu tam anlayamadım: \"{text}\". Görevi değiştirmedim. "
                "Neyi değiştireyim, biraz daha açık yazar mısın?"
            )
        elif kind == "new_task":
            self._enqueue(command.text or text)
        elif task.finished:
            # The task ended while the message was being read
            self._enqueue(command.text or text)
        elif kind == "pause":
            task.pause()
            self.emit("Duraklatıyorum. Başlamış adım bitince beklerim. Sürdürmek için 'devam' yaz.")
        elif kind == "resume":
            if task.paused:
                self._resume(task)
            else:
                self.emit("Zaten çalışıyorum. " + task.status())
        elif kind == "change":
            self._change(command.text, task)
        elif kind == "note":
            self._note(command.text or text, task)

    def _enqueue(self, text: str) -> None:
        self.queue.append(Request(text))
        self._idle.clear()
        self._wake.set()
        if self.current is not None:
            self.emit(f"Bunu sıraya aldım, şu anki görevden sonra yapacağım: \"{text}\"")

    def _cancel(self) -> None:
        waiting = len(self.queue)
        self.queue.clear()
        self.emit(
            "İptal ediyorum, yeni adım atmayacağım."
            + (f" Sıradaki {waiting} işi de sildim." if waiting else "")
            + (" Arka plandaki kod görevi sürüyor." if self.job.running else "")
        )
        self._stop_current()

    def _stop_current(self) -> None:
        if self.current is not None:
            self.current.cancel()
        if self._question is not None and not self._question.done():
            self._question.set_result(False)

    def _change(self, request: str, task: LiveTask) -> None:
        if task.acted:
            # Repeating a general task could repeat actions that are already done.
            self._note(f"The request is now: {request}", task, shown=request)
            return
        if task.paused:
            task.changed_request = request
            self.emit(f"İsteği şöyle güncelledim: \"{request}\". 'devam' deyince uygulayacağım.")
            return
        self.emit(f"İsteği şöyle güncelledim: \"{request}\". Yeniden başlıyorum.")
        self._restart(request, task)

    def _restart(self, request: str, task: LiveTask) -> None:
        task.restart(request)
        if self._question is not None and not self._question.done():
            self._question.set_result(False)

    def _note(self, note: str, task: LiveTask, shown: str | None = None) -> None:
        if task.stage == "report":
            self._enqueue(shown or note)
            return
        task.add_note(note)
        task.kept_notes.append(note)
        self.emit(f"Tamam, bunu da dikkate alacağım: \"{shown or note}\"")

    # Websites

    def _agent(self):
        session = getattr(self.router, "sessions", {}).get(self.router.active)
        return session.agent if session is not None else None

    def _planned_sources(self, task: LiveTask) -> list[str]:
        # Before that stage the agent still remembers an older search
        if task.stage == "work":
            return []
        planned = getattr(self._agent(), "planned_sources", None)
        return planned() if planned is not None else []

    async def _change_sources(
        self, command: Command, text: str, task: LiveTask, resume: bool = False,
    ) -> None:
        # The search starts again anyway, so change the plan of the new search.
        if task.paused and task.changed_request is not None:
            self._defer(command, text, task, resume)
            return

        result = None
        deadline = time.monotonic() + PLANNING_TIMEOUT
        while not (task.stopped or task.finished or task.acted or task.stage == "report"):
            update = getattr(self._agent(), "update_sources", None)
            if task.stage == "research" and update is not None:
                result = update(command.add, command.remove)
            if result is not None or time.monotonic() > deadline:
                break
            if task.paused:
                # The plan cannot be finished now
                self._defer(command, text, task, resume)
                return
            await asyncio.sleep(0.1)

        if task.cancelled or self.closing:
            return
        if task.finished or task.stage == "report":
            self._enqueue(text)
        elif result is None:
            self._note(text, task)
        elif result.restart:
            self._change(f"{task.request}\n{text}", task)
        else:
            self.emit(result.message)
            if result.changed:
                task.add_note(result.note)

    def _defer(self, command: Command, text: str, task: LiveTask, resume: bool) -> None:
        task.deferred.append((command, text))
        if not resume:
            self.emit(f"Tamam, 'devam' deyince uygulayacağım: \"{text}\"")

    # Confirmations

    async def confirm(self, tool: str, arguments: dict, reason: str) -> bool:
        """Ask before a sensitive action. Only a clear yes allows it."""
        async with self._confirm_lock:
            task = self.current
            if task is None or task.stopped:
                return False
            self._question = asyncio.get_running_loop().create_future()
            self._question_at = time.monotonic()
            task.asking = True
            self.emit(
                "ONAY GEREKİYOR\n"
                f"  İşlem: {tool}\n  Ayrıntı: {show_arguments(arguments)}\n  Neden: {reason}\n"
                "  İzin veriyor musun? (evet / hayır)"
            )
            try:
                return await self._question
            finally:
                self._question = None
                task.asking = False
                task.last_message_at = time.monotonic()

    def _answer(self, text: str) -> None:
        if self._question.done():
            return
        words = plain(text)
        command = parse_command(text)
        if command is not None and command.kind == "cancel":
            self._cancel()
        elif words in NO:
            self._question.set_result(False)
            self.emit("Tamam, bu işlemi yapmıyorum.")
        elif words not in YES:
            self.emit("Önce onayı yanıtla: 'evet' veya 'hayır' yaz. Görevi durdurmak için 'iptal' yaz.")
        elif time.monotonic() - self._question_at < MIN_ANSWER_SECONDS:
            self.emit("Soru yeni çıktı. Okuduktan sonra tekrar 'evet' yaz.")
        else:
            self._question.set_result(True)

    # Tasks

    async def work(self) -> None:
        """Run requests until the session is closed."""
        try:
            while not self.closing:
                request = self._next()
                if request is None:
                    self._idle.set()
                    self._wake.clear()
                    await self._wake.wait()
                    continue
                await self._run(request)
        finally:
            self.closing = True
            await self.job.close()
            for job in list(self._background):
                job.cancel()
            await asyncio.gather(*self._background, return_exceptions=True)
            self._idle.set()

    def _next(self) -> Request | None:
        if not self.queue or (self.waiting_for_answer and not self.queue[0].restarted):
            return None
        return self.queue.popleft()

    async def _run(self, request: Request) -> None:
        self._idle.clear()
        task = LiveTask(
            request.text, emit=self.emit, confirm=self.confirm, job=self.job,
            restarted=request.restarted,
        )
        for note in request.notes:
            task.add_note(note)
            task.kept_notes.append(note)
        self.current = task
        for command, text in request.deferred:
            self._start_interpreting(text, task, command)
        token = CURRENT.set(task)
        pulse = asyncio.ensure_future(self._heartbeat(task))
        started = time.perf_counter()
        options = {"workflow": request.workflow} if request.workflow else {}

        answer = failure = None
        try:
            answer = await self.router.run(request.text, **options)
        except HotelWorkflowError as exc:
            print(f"[Hotel] {type(exc.__cause__).__name__}: {exc}", file=sys.stderr)
            failure = "Otel işlemi tamamlanamadı. Diğer oturumlar açık kalıyor."
        except Exception as exc:
            # One failed request must not end the whole session.
            print(f"[Error] {type(exc).__name__}: {exc}", file=sys.stderr)
            traceback.print_exc()
            failure = "Bir hata oluştu, bu isteği tamamlayamadım. Yeni bir istek yazabilirsin."
        finally:
            CURRENT.reset(token)
            pulse.cancel()
            task.finished = True
            self.current = None

        print(f"[Timing] Total: {time.perf_counter() - started:.2f} seconds")
        self._finish(task, answer, failure)

    def _finish(self, task: LiveTask, answer, failure) -> None:
        self.waiting_for_answer = False

        if task.cancelled:
            self.emit("İptal ettim. Açık sayfaları kapatmadım." + (
                f" İptal ettiğinde bir adım sürüyordu ({task.unfinished_action}); "
                "o adım tamamlanmış olabilir, geri almadım."
                if task.unfinished_action else ""
            ))
            return

        if task.restart_request is not None:
            workflow = self.router.active
            self.queue.appendleft(Request(
                task.restart_request, restarted=True,
                workflow=workflow if isinstance(workflow, Workflow) else None,
                notes=tuple(task.kept_notes), deferred=tuple(task.deferred),
            ))
            return

        self.emit(failure or str(answer))

        # Instructions that arrived too late for the last model call
        if task.unread_notes and failure is None:
            self._enqueue(". ".join(task.unread_notes))

        waiting = getattr(self.router, "waiting_for_user", None)
        self.waiting_for_answer = waiting is not None and waiting() is True
        if self.queue:
            self.emit(
                "Sıradaki işe, bu soruyu yanıtladıktan sonra geçeceğim."
                if self.waiting_for_answer
                else f"Sıradaki işe geçiyorum: \"{self.queue[0].text}\""
            )

    async def _heartbeat(self, task: LiveTask) -> None:
        """Say what is still running after a silent period."""
        while not task.stopped:
            await asyncio.sleep(min(1, self.heartbeat / 4))
            silent = time.monotonic() - task.last_message_at
            if silent >= self.heartbeat and not (task.paused or task.asking or task.stopped):
                task.last_message_at = time.monotonic()
                self.emit(f"Hâlâ çalışıyorum: {task.activity}.")
