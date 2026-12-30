"""Messages, cancelling and changing a task while it runs. Offline."""
import asyncio
import contextlib
import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from core.flight.agent import JarvisAgent
from core.flight.browser import BrowserManager
from core.live import session as live_session
from core.live.background import job_command
from core.live.console import input_line, read_lines
from core.live.commands import Command, parse_command, read_model_answer, split_resume
from core.live.progress import describe, describe_result
from core.live.session import LiveSession
from core.live.sources import update_research_sources
from core.live.task import CURRENT, LiveTask, current, set_stage
from core.research.comparison_state import ComparisonResult, ComparisonState, SourceStatus
from core.research.research_controller import ResearchController
from core.research.research_state import ResearchState
from core.router import JarvisRouter, Workflow
from core.security.middleware import ask_user_confirmation
from tests.test_modular import FLIGHT, FakeLLM, ready_airports, tool_request


class CommandTests(unittest.TestCase):
    def test_clear_commands(self):
        for text, kind in (
            ("iptal", "cancel"), ("DUR", "cancel"), ("Görevi iptal et!", "cancel"),
            ("bekle", "pause"), ("Dur bir dakika", "pause"), ("devam et", "resume"),
            ("ne durumdasın?", "status"),
        ):
            with self.subTest(text=text):
                self.assertEqual(parse_command(text), Command(kind))

    def test_many_ways_to_continue(self):
        for text in (
            "devam", "Devam et.", "şimdi devam et", "devam edebilirsin", "hadi devam",
            "Hadi devam et artık", "tamam devam edelim", "tamam şimdi devam edebilirsin",
            "göreve devam et", "sürdür", "ok continue", "devam lütfen",
        ):
            with self.subTest(text=text):
                self.assertEqual(parse_command(text), Command("resume"))
        for text in ("devam etme", "devam eden uçuş olsun", "devamını göster"):
            with self.subTest(text=text):
                self.assertIsNone(parse_command(text))
                self.assertEqual(split_resume(text), (text, False))

    def test_change_and_continue_in_one_message(self):
        for text, rest in (
            ("kişi sayısını 1 yap ve devam et", "kişi sayısını 1 yap"),
            ("Kişi sayısını 1 yapıp devam et", "Kişi sayısını 1 yapıp"),
            ("İstanbul değil İzmir olsun, şimdi devam edebilirsin", "İstanbul değil İzmir olsun"),
            ("Enuygun'a da bak sonra hadi devam", "Enuygun'a da bak"),
            ("devam et ama 3 yetişkin olsun", "3 yetişkin olsun"),
        ):
            with self.subTest(text=text):
                self.assertEqual(split_resume(text), (rest, True))

    def test_website_commands(self):
        for text, add, remove in (
            ("Enuygun'a da bak", ["Enuygun"], []),
            ("enuyguna bakma", [], ["Enuygun"]),
            ("Google Flights'ı listeden çıkar", [], ["Google Flights"]),
            ("ayrıca Enuygun ve Ucuzabilet ekle", ["Ucuzabilet", "Enuygun"], []),
        ):
            with self.subTest(text=text):
                command = parse_command(text)
                self.assertEqual(command.kind, "sources")
                self.assertCountEqual(command.add, add)
                self.assertCountEqual(command.remove, remove)

    def test_other_sentences_go_to_the_model(self):
        for text in (
            "3 yetişkin olsun, enuyguna da bak", "Enuygun pahalı mı?", "iptal edilebilir bilet olsun",
            "Enuygun'a bakma Pegasus'a bak", "beklemeden devam eden uçuş olsun",
        ):
            with self.subTest(text=text):
                self.assertIsNone(parse_command(text))

    def test_model_answers_are_checked(self):
        ok = read_model_answer('```json\n{"action":"change","updated_request":"3 kişi"}\n```', "x")
        self.assertEqual(ok, Command("change", text="3 kişi"))
        for bad in ("", "[]", "{", '{"action":"change"}', '{"action":"delete"}',
                    '{"action":"sources","add_sources":["evil.com"]}'):
            self.assertEqual(read_model_answer(bad, "x").kind, "unclear", bad)


class ProgressTests(unittest.TestCase):
    def test_steps_are_described_without_typed_text(self):
        for name, args, expected in (
            ("browser_navigate", {"url": "https://web.flypgs.com/booking"}, "Pegasus sayfasını açıyorum"),
            ("browser_click", {"element": "Nereye airport field"}, "varış yerini seçiyorum"),
            ("browser_click", {"element": "25 Ocak 2027 return date"}, "dönüş tarihini seçiyorum"),
            ("browser_type", {"element": "Password", "text": "gizli"}, "bilgileri giriyorum"),
            ("browser_click", {"element": "Something"}, None),
            ("research_status", {}, None),
        ):
            self.assertEqual(describe(name, args), expected)

    def test_failed_page_is_not_called_open(self):
        args = {"url": "https://www.enuygun.com/"}
        self.assertEqual(
            describe_result("browser_navigate", args, SimpleNamespace(status="success", content="ok")),
            "Enuygun açıldı.",
        )
        self.assertIn("açılmadı", describe_result(
            "browser_navigate", args, SimpleNamespace(status="error", content="x")))

    def test_same_sentence_is_not_repeated(self):
        said = []

        async def run():
            task = LiveTask("x", emit=said.append)
            for message in ("a", "b", "a"):
                task.say(message)
            task.cancel()
            task.say("c")
        asyncio.run(run())
        self.assertEqual(said, ["a", "b"])


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.state = ComparisonState(
            query="x", category="flight", planned_sources=["Pegasus", "Enuygun"], list_flight_offers=True,
        )
        self.research = ResearchState(
            query="x", max_steps=None, allowed_domains={"flypgs.com", "pegasusairlines.com", "enuygun.com"},
        )

    def change(self, add=(), remove=()):
        return update_research_sources(
            self.state, self.research, list(add), list(remove), cycles_per_source=35)

    def test_add_and_remove_keep_other_results(self):
        self.state.start_source("Pegasus")
        for source in ("Pegasus", "Enuygun"):
            self.state.add_result(ComparisonResult(source=source, title=source, url="https://x"))
        result = self.change(add=["Ucuzabilet"], remove=["Pegasus"])
        self.assertTrue(result.changed)
        self.assertEqual(self.state.planned_sources, ["Enuygun", "Ucuzabilet"])
        self.assertEqual([r.source for r in self.state.results], ["Enuygun"])
        self.assertIsNone(self.state.get_researching_source_state())
        self.assertTrue(self.research.is_domain_allowed("ucuzabilet.com"))
        self.assertFalse(self.research.is_domain_allowed("flypgs.com"))
        new = ComparisonResult(source="Enuygun", title="b", url="https://x")
        self.state.add_result(new)
        self.assertEqual(len({r.result_id for r in self.state.results}), 2)

    def test_refused_changes_leave_the_plan_alone(self):
        for add, remove in (([], ["Pegasus", "Enuygun"]), (["Trendyol"], []), (["Pegasus"], [])):
            self.assertFalse(self.change(add, remove).changed)
        self.assertEqual(self.state.planned_sources, ["Pegasus", "Enuygun"])


class SlowModel(FakeMessagesListChatModel):
    """Answers only after release(), like a slow provider."""
    def bind_tools(self, tools, **kwargs):
        return self

    async def _agenerate(self, *args, **kwargs):
        await asyncio.sleep(30)


class FakeAgent:
    def __init__(self):
        self.updates, self.question = [], False

    def planned_sources(self):
        return ["Pegasus"]

    def is_waiting_for_user(self):
        return self.question


class FakeRouter:
    """Runs a small task that can be stopped at checkpoints."""
    def __init__(self, behavior):
        self.behavior = behavior
        self.active = Workflow.FLIGHT
        self.agent = FakeAgent()
        self.sessions = {Workflow.FLIGHT: SimpleNamespace(agent=self.agent)}
        self.started = []

    def waiting_for_user(self):
        return self.agent.question

    async def run(self, prompt, **options):
        self.started.append((prompt, options))
        from core.planning.task_runtime import TaskCancelledError
        try:
            return await self.behavior(prompt, current())
        except TaskCancelledError:
            return ""


async def until(check, seconds=10):
    for _ in range(int(seconds / 0.01)):
        if check():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("The expected state was not reached.")


class SessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.said = []
        self.release = asyncio.Event()
        quiet = contextlib.redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    async def start(self, behavior=None, answer="{}", **options):
        async def steps(prompt, task):
            set_stage("research")
            while not self.release.is_set():
                await task.checkpoint()
                await asyncio.sleep(0.005)
            task.read_notes()
            return f"bitti: {prompt}"

        self.router = FakeRouter(behavior or steps)
        self.session = LiveSession(
            self.router, FakeLLM(AIMessage(content=answer)), self.said.append, **options)
        self.worker = asyncio.create_task(self.session.work())
        self.addAsyncCleanup(self.stop)

    async def stop(self):
        self.session.close()
        await asyncio.wait_for(self.worker, 3)

    async def begin(self, text="ilk iş"):
        self.session.handle_line(text)
        await until(lambda: self.session.current is not None)
        return self.session.current

    def heard(self, part):
        return any(part in message for message in self.said)

    async def test_cancel_stops_the_task_and_the_queue(self):
        await self.start(answer='{"action":"new_task"}')
        await self.begin()
        self.session.handle_line("Chrome'u aç")
        await until(lambda: self.session.queue)
        self.session.handle_line("iptal")
        await until(lambda: self.heard("İptal ettim"))
        self.assertTrue(self.heard("Sıradaki 1 işi de sildim"))
        self.assertEqual(len(self.router.started), 1)
        self.assertFalse(self.heard("bitti"))
        self.release.set()
        self.session.handle_line("yeni iş")
        await until(lambda: self.heard("bitti: yeni iş"))

    async def test_pause_and_resume(self):
        steps = []

        async def count(prompt, task):
            while len(steps) < 40:
                await task.checkpoint()
                steps.append(1)
                await asyncio.sleep(0.005)
            return "tamam"
        await self.start(count)
        await self.begin()
        self.session.handle_line("bekle")
        await asyncio.sleep(0.05)
        before = len(steps)
        await asyncio.sleep(0.1)
        self.assertEqual(len(steps), before)
        self.session.handle_line("ne durumdasın")
        self.assertTrue(self.heard("Duraklattım"))
        self.session.handle_line("devam")
        await until(lambda: self.heard("tamam"))

    async def test_cancel_works_while_paused(self):
        await self.start()
        await self.begin()
        self.session.handle_line("bekle")
        self.session.handle_line("iptal")
        await until(lambda: self.heard("İptal ettim"))

    async def test_paused_task_is_updated_and_waits_for_continue(self):
        await self.start(answer=json.dumps({"action": "change", "updated_request": "1 yetişkin"}))
        task = await self.begin("2 yetişkin")
        self.session.handle_line("bekle")
        self.session.handle_line("kişi sayısını 1 yap")
        await until(lambda: self.heard("'devam' deyince uygulayacağım"))
        await asyncio.sleep(0.05)
        self.assertTrue(task.paused)
        self.assertEqual(len(self.router.started), 1)
        self.session.handle_line("şimdi devam edebilirsin")
        await until(lambda: len(self.router.started) == 2)
        self.assertEqual(self.router.started[1][0], "1 yetişkin")
        self.assertTrue(self.session.current.restarted)

    async def test_paused_change_and_continue_in_one_message(self):
        await self.start(answer=json.dumps({"action": "change", "updated_request": "1 yetişkin"}))
        await self.begin("2 yetişkin")
        self.session.handle_line("bekle")
        self.session.handle_line("kişi sayısını 1 yap ve devam et")
        await until(lambda: len(self.router.started) == 2)
        self.assertEqual(self.router.started[1][0], "1 yetişkin")
        self.assertFalse(self.session.current.paused)

    async def test_every_paused_update_reaches_the_new_search(self):
        await self.start(answer='{"action":"note","note":"sabah uçuşu"}')
        changes = []

        def update(add, remove):
            changes.append((self.session.current.request, add))
            return SimpleNamespace(changed=True, restart=False, message="Enuygun eklendi.", note="N")
        self.router.agent.update_sources = update
        await self.begin("2 yetişkin")
        self.session.handle_line("bekle")
        self.session.handle_line("sabah olsun")
        await until(lambda: self.heard("dikkate alacağım"))
        self.assertTrue(self.session.current.paused)
        self.session.llm = FakeLLM(AIMessage(content=json.dumps(
            {"action": "change", "updated_request": "1 yetişkin"})))
        self.session.handle_line("1 kişi yap")
        await until(lambda: self.heard("İsteği şöyle güncelledim"))
        self.session.handle_line("Enuygun'a da bak")
        await until(lambda: self.heard("uygulayacağım: \"Enuygun'a da bak\""))
        self.session.handle_line("hadi devam")
        await until(lambda: changes)
        self.assertEqual(changes, [("1 yetişkin", ["Enuygun"])])
        self.assertIn("sabah uçuşu", self.session.current.notes)

    async def test_unclear_message_keeps_the_pause(self):
        await self.start(answer="bilmiyorum")
        task = await self.begin()
        self.session.handle_line("bekle")
        self.session.handle_line("şey yap ve devam et")
        await until(lambda: self.heard("tam anlayamadım"))
        await asyncio.sleep(0.05)
        self.assertTrue(task.paused)

    async def test_changed_value_restarts_with_the_same_agent(self):
        await self.start(answer=json.dumps({"action": "change", "updated_request": "3 yetişkin"}))
        await self.begin("2 yetişkin")
        self.session.handle_line("3 kişi olsun")
        await until(lambda: len(self.router.started) == 2)
        self.assertEqual(self.router.started[1], ("3 yetişkin", {"workflow": Workflow.FLIGHT}))
        self.assertTrue(self.session.current.restarted)
        self.assertFalse(self.heard("bitti"))

    async def test_change_does_not_repeat_finished_actions(self):
        async def act(prompt, task):
            task.acted = True
            await self.release.wait()
            return " | ".join(task.read_notes())
        await self.start(act, answer=json.dumps({"action": "change", "updated_request": "Word'ü aç"}))
        await self.begin("Excel'i aç")
        self.session.handle_line("Word olsun")
        await until(lambda: self.heard("dikkate alacağım"))
        self.release.set()
        await until(lambda: self.heard("The request is now: Word'ü aç"))
        self.assertEqual(len(self.router.started), 1)

    async def test_late_note_is_not_lost(self):
        async def ignore_notes(prompt, task):
            await self.release.wait()
            return f"bitti: {prompt}"
        await self.start(ignore_notes, answer='{"action":"note","note":"sabah uçuşu"}')
        await self.begin()
        self.session.handle_line("sabah olsun")
        await until(lambda: self.heard("dikkate alacağım"))
        self.release.set()
        await until(lambda: self.heard("bitti: sabah uçuşu"))

    async def test_website_change_waits_for_the_plan(self):
        await self.start()
        ready = []
        update = SimpleNamespace(changed=True, restart=False, message="Enuygun eklendi.", note="N")
        self.router.agent.update_sources = lambda add, remove: update if ready else None
        task = await self.begin()
        self.session.handle_line("Enuygun'a da bak")
        await asyncio.sleep(0.05)
        self.assertFalse(self.heard("eklendi"))
        ready.append(1)
        await until(lambda: self.heard("Enuygun eklendi."))
        self.assertEqual(task.notes, ["N"])

    async def test_unclear_message_changes_nothing(self):
        await self.start(answer="bilmiyorum")
        task = await self.begin()
        self.session.handle_line("şey yap")
        await until(lambda: self.heard("tam anlayamadım"))
        self.assertFalse(task.stopped)
        self.assertEqual(task.notes, [])

    async def test_queued_task_does_not_answer_an_open_question(self):
        async def ask(prompt, task):
            await self.release.wait()
            self.router.agent.question = prompt == "uçuş"
            return f"cevap: {prompt}"
        await self.start(ask, answer='{"action":"new_task"}')
        await self.begin("uçuş")
        self.session.handle_line("Chrome'u aç")
        await until(lambda: self.session.queue)
        self.release.set()
        await until(lambda: self.heard("bu soruyu yanıtladıktan sonra"))
        await asyncio.sleep(0.05)
        self.assertEqual(len(self.router.started), 1)
        self.session.handle_line("SAW")
        await until(lambda: self.heard("cevap: Chrome'u aç"))
        self.assertEqual([p for p, _ in self.router.started], ["uçuş", "SAW", "Chrome'u aç"])

    async def test_only_a_fresh_yes_confirms(self):
        async def pay(prompt, task):
            allowed = await ask_user_confirmation("pay", {"amount": 5}, "money")
            await task.checkpoint()
            return f"izin={allowed}"
        await self.start(pay)

        async def ask_again():
            self.said.clear()
            self.session.handle_line("öde")
            await until(lambda: self.heard("ONAY GEREKİYOR"))

        await ask_again()
        self.session.handle_line("evet")
        self.assertTrue(self.heard("Soru yeni çıktı"))
        self.session.handle_line("tamam olur")
        self.assertTrue(self.heard("Önce onayı yanıtla"))
        with patch.object(live_session, "MIN_ANSWER_SECONDS", 0):
            self.session.handle_line("evet")
        await until(lambda: self.heard("izin=True"))

        await ask_again()
        self.session.handle_line("hayır")
        await until(lambda: self.heard("izin=False"))

        await ask_again()
        self.session.handle_line("iptal")
        await until(lambda: self.heard("İptal ettim"))
        self.assertFalse(self.heard("izin="))

    async def test_input_line_shows_whose_turn_it_is(self):
        def shown(**options):
            return "".join(text for _, text in input_line(self.session, **options))

        await self.start()
        self.assertIn("SIRA SENDE", shown())
        task = await self.begin()
        await until(lambda: task.stage == "research")
        task.activity = "fiyatları okuyorum " * 20
        self.assertIn("JARVIS ÇALIŞIYOR (0 sn): fiyatları", shown())
        self.assertLess(len(shown(columns=60).split("\n")[0]), 60)
        self.assertEqual(shown(finished=True), "You: ")
        self.session.handle_line("bekle")
        self.assertIn("DURAKLATILDI", shown())
        self.session.handle_line("devam")
        self.assertIn("ÇALIŞIYOR", shown())

        asking = asyncio.create_task(self.session.confirm("t", {}, "r"))
        await until(lambda: self.session.state == "confirm")
        self.assertIn("ONAYIN GEREKİYOR", shown())
        self.session.handle_line("hayır")
        self.assertFalse(await asking)

        self.session.handle_line("iptal")
        self.assertIn("DURDURULUYOR", shown())
        await until(lambda: self.session.current is None)
        self.assertIn("SIRA SENDE", shown())

    async def test_text_is_kept_when_the_view_changes(self):
        from prompt_toolkit import PromptSession
        from prompt_toolkit.input import create_pipe_input
        from prompt_toolkit.output import DummyOutput

        await self.start()
        await self.begin()
        with create_pipe_input() as keyboard:
            prompt = PromptSession(input=keyboard, output=DummyOutput())
            reader = asyncio.create_task(read_lines(prompt, self.session))
            keyboard.send_text("yeni ")
            await until(lambda: prompt.default_buffer.text == "yeni ")
            self.release.set()
            await until(lambda: self.session.state == "ready")
            keyboard.send_text("istek\r")
            await until(lambda: self.heard("bitti: yeni istek"))
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)

    async def test_silence_is_broken_while_working(self):
        await self.start(heartbeat=0.05)
        await self.begin()
        await until(lambda: self.heard("Hâlâ çalışıyorum"))

    async def test_exit_stops_a_running_task(self):
        await self.start()
        await self.begin()
        self.session.handle_line("exit")
        await asyncio.wait_for(self.worker, 3)

    # A coding job next to the normal tasks

    async def begin_job(self, result=None):
        """Start a coding job from a normal request, as coding_delegate does."""
        self.finish = asyncio.Event()

        async def work():
            waiting = {asyncio.ensure_future(self.finish.wait()),
                       asyncio.ensure_future(current().wait_until_stopped())}
            await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
            for future in waiting:
                future.cancel()
            return result or {"success": True, "changed_files": ["a.html"], "answer": "hazır\x1b[2J"}

        async def steps(prompt, task):
            if prompt == "kod yaz":
                task.job.start("ChatGPT", "C:/x/Oyun", work)
            elif prompt == "uzun iş":
                while not self.release.is_set():
                    await task.checkpoint()
                    await asyncio.sleep(0.005)
            return f"bitti: {prompt}"

        await self.start(steps)
        self.session.handle_line("kod yaz")
        await until(lambda: self.heard("bitti: kod yaz"))
        self.assertTrue(self.session.job.running)

    async def test_other_requests_run_during_a_coding_job(self):
        await self.begin_job()
        self.assertEqual(self.session.state, "ready")
        self.assertIn("ChatGPT kod yazıyor", input_line(self.session)[0][1])
        self.session.handle_line("sesi 40 yap")
        await until(lambda: self.heard("bitti: sesi 40 yap"))
        self.assertTrue(self.session.job.running)
        self.finish.set()
        await until(lambda: self.heard("KOD GÖREVİ BİTTİ"))
        message = self.said[-1]
        self.assertIn("a.html", message)
        self.assertNotIn("\x1b", message)
        self.assertNotIn("ChatGPT kod", input_line(self.session)[0][1])

    async def test_cancel_stops_only_what_the_user_means(self):
        await self.begin_job()
        self.session.handle_line("uzun iş")
        await until(lambda: self.session.current is not None)
        self.session.handle_line("iptal")
        await until(lambda: self.heard("İptal ettim"))
        self.assertTrue(self.session.job.running)
        # Nothing else runs now, so "iptal" must not stop the job silently
        self.session.handle_line("iptal")
        self.assertTrue(self.heard("Şu an önümde başka iş yok"))
        self.assertTrue(self.session.job.running)

        self.session.handle_line("uzun iş")
        await until(lambda: self.session.current is not None)
        self.session.handle_line("kod görevini iptal et")
        await until(lambda: self.heard("Kod görevini durdurdum"))
        self.assertFalse(self.session.current.stopped)
        self.release.set()

    async def test_status_failure_and_exit(self):
        await self.begin_job({"success": False, "error": "usage limit"})
        self.session.handle_line("kod ne durumda?")
        self.assertIn("ChatGPT kod üzerinde", self.said[-1])
        self.session.handle_line("exit")
        self.assertFalse(self.session.closing)
        self.assertIn("tekrar 'exit'", self.said[-1])
        # Another message takes the first "exit" back
        self.session.handle_line("kod ne durumda")
        self.session.handle_line("exit")
        self.assertFalse(self.session.closing)
        self.finish.set()
        await until(lambda: self.heard("TAMAMLANAMADI"))
        self.assertTrue(self.heard("usage limit"))
        self.session.handle_line("exit")
        await asyncio.wait_for(self.worker, 3)

    async def test_second_exit_stops_the_job(self):
        await self.begin_job()
        self.session.handle_line("exit")
        self.session.handle_line("exit")
        await asyncio.wait_for(self.worker, 3)
        self.assertFalse(self.session.job.running)
        self.assertTrue(self.heard("Kod görevini durdurdum"))

    async def test_result_waits_until_a_confirmation_is_answered(self):
        await self.begin_job()

        async def ask(prompt, task):
            return str(await task.confirm("file_delete", {"path": "a"}, "x"))

        self.router.behavior = ask
        self.session.handle_line("dosyayı sil")
        await until(lambda: self.session.state == "confirm")
        self.finish.set()
        await asyncio.sleep(0.2)
        self.assertFalse(self.heard("KOD GÖREVİ"))
        self.session.handle_line("hayır")
        await until(lambda: self.heard("KOD GÖREVİ BİTTİ"))

    def test_messages_about_the_job(self):
        for text, kind in (
            ("Kod görevini iptal et", "cancel"), ("ChatGPT'yi durdur", "cancel"),
            ("arka plandaki işi iptal et", "cancel"), ("kod bitti mi?", "status"),
            ("kod görevini iptal etme", None), ("kodu durdurma", None),
            ("kod görevinden vazgeçme", None), ("iptal", None), ("müziği durdur", None),
            ("bana kod yaz", None), ("kodak fotoğraflarının durumu", None),
        ):
            with self.subTest(text=text):
                self.assertEqual(job_command(text), kind)


class AgentTests(unittest.IsolatedAsyncioTestCase):
    """The real agent graph with the live middleware."""
    def make(self, llm, tools=()):
        browser = BrowserManager()
        return JarvisAgent(llm, list(tools), observation_store=browser.observations, browser_manager=browser)

    async def run_live(self, agent, prompt, task):
        token = CURRENT.set(task)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                return await agent.run(prompt)
        finally:
            CURRENT.reset(token)

    async def test_cancel_does_not_wait_for_the_model(self):
        llm = FakeLLM()
        llm.model = SlowModel(responses=[AIMessage(content="geç")])
        task = LiveTask("merhaba", emit=lambda m: None)
        run = asyncio.create_task(self.run_live(self.make(llm), "merhaba", task))
        await asyncio.sleep(0.3)
        task.cancel()
        self.assertEqual(await asyncio.wait_for(run, 3), "")

    async def test_started_tool_finishes_and_the_next_one_does_not_start(self):
        done = []
        task = LiveTask("x", emit=lambda m: None)

        @tool
        async def browser_click(element: str) -> str:
            """Click."""
            task.cancel()
            await asyncio.sleep(0.05)
            done.append(element)
            return "ok"

        llm = FakeLLM(
            tool_request("browser_click", "1", element="Nereye"),
            tool_request("browser_click", "2", element="Nereden"),
            AIMessage(content="son"),
        )
        agent = self.make(llm, [browser_click])
        self.assertEqual(await self.run_live(agent, "merhaba", task), "")
        self.assertEqual(done, ["Nereye"])
        self.assertEqual(task.unfinished_action, "varış yerini seçiyorum")
        # The conversation is still usable after the interruption.
        llm.model.i = 2
        self.assertEqual(await self.run_live(agent, "selam", LiveTask("selam", emit=lambda m: None)), "son")

    async def test_note_reaches_the_next_model_call(self):
        seen = []

        class Recorder(FakeMessagesListChatModel):
            def bind_tools(self, tools, **kwargs):
                return self

            def _generate(self, messages, *args, **kwargs):
                seen.append(messages[0].text)
                return super()._generate(messages, *args, **kwargs)

        llm = FakeLLM()
        llm.model = Recorder(responses=[AIMessage(content="tamam")])
        task = LiveTask("merhaba", emit=lambda m: None)
        task.add_note("kısa cevap ver")
        self.assertEqual(await self.run_live(self.make(llm), "merhaba", task), "tamam")
        self.assertIn("kısa cevap ver", seen[0])
        self.assertEqual(task.unread_notes, [])

    async def test_restarted_flight_reuses_the_confirmed_airport(self):
        agent = self.make(FakeLLM())
        agent._remember_airports(SimpleNamespace(
            departure_city="istanbul", departure_airports=["SAW"],
            arrival_city="berlin", arrival_airports=["BER"],
        ))

        def lookup(prompt):
            return {
                "status": "airport_choice_required",
                "flight_request": SimpleNamespace(
                    original_prompt=prompt, departure_city="İstanbul", arrival_city="Berlin"),
                "departure": {"status": "airport_choice_required",
                              "airports": [{"iata_code": "IST"}, {"iata_code": "SAW"}]},
                "arrival": {"status": "resolved", "airports": [{"iata_code": "BER"}]},
            }
        for prompt, code in (("3 yetişkin", "SAW"), ("IST kalkışlı olsun", "IST")):
            result = lookup(prompt)
            agent._reuse_confirmed_airports(result)
            self.assertEqual(result["status"], "ready")
            self.assertEqual(result["departure"]["airports"], [{"iata_code": code}])
        other = lookup("x")
        other["flight_request"].departure_city = "Londra"
        agent._reuse_confirmed_airports(other)
        self.assertEqual(other["status"], "airport_choice_required")

    async def test_changed_search_does_not_use_the_old_page(self):
        agent = self.make(FakeLLM())
        self.assertFalse(agent._flight_source_not_opened())
        state = ComparisonState(
            query="x", category="flight", planned_sources=["Pegasus", "Enuygun"], list_flight_offers=True)
        research = ResearchState(query="x", allowed_domains={"flypgs.com", "enuygun.com"})
        agent.current_comparison_state = state
        agent.research_controller = ResearchController(research)
        self.assertTrue(agent._flight_source_not_opened())
        state.start_source("Pegasus")
        self.assertTrue(agent._flight_source_not_opened())
        research.register_source("web.flypgs.com")
        self.assertFalse(agent._flight_source_not_opened())
        # The next website needs its own page as well.
        state.complete_source("Pegasus", SourceStatus.BLOCKED, "x")
        state.start_source("Enuygun")
        self.assertTrue(agent._flight_source_not_opened())

    async def test_old_page_can_be_read_but_not_used(self):
        used = []

        @tool
        async def browser_click(element: str) -> str:
            """Click."""
            used.append("click")
            return "ok"

        @tool
        async def browser_find(text: str) -> str:
            """Find."""
            used.append("find")
            return "ok"

        agent = self.make(FakeLLM(
            tool_request("browser_click", "1", element="x"),
            tool_request("browser_find", "2", text="x"),
            AIMessage(content="son"),
        ), [browser_click, browser_find])
        setup = SimpleNamespace(
            source_selection=SimpleNamespace(needs_clarification=False),
            state=ComparisonState(query=FLIGHT, category="flight", planned_sources=["Pegasus"]),
        )
        with (
            patch("core.flight.agent.prepare_flight_request", side_effect=ready_airports),
            patch("core.flight.agent.create_comparison_state", return_value=setup),
        ):
            agent.max_research_continuations = 0
            await self.run_live(agent, FLIGHT, LiveTask(FLIGHT, emit=lambda m: None))
        self.assertNotIn("click", used)
        self.assertIn("find", used)

    async def test_running_flight_search_can_be_changed(self):
        """Add a website, change the passengers, then cancel in a real agent."""
        said, setups, calls = [], [], []

        @tool
        async def browser_find(text: str) -> str:
            """Find."""
            calls.append(text)
            await asyncio.sleep(0.02)
            return "yok"

        async def setup(prompt, llm, config=None, source_prompt=None):
            setups.append(prompt)
            return SimpleNamespace(
                source_selection=SimpleNamespace(needs_clarification=False),
                state=ComparisonState(query=prompt, category="flight", planned_sources=["Pegasus"]),
            )

        class LocalBrowser(BrowserManager):
            async def start(self):
                self.tools = [browser_find]

            async def stop(self):
                pass

        # The same step is repeated until the user changes something
        changed = FLIGHT.replace("2 yetişkin", "3 yetişkin")
        agent_llm = FakeLLM(*(
            tool_request("browser_find", str(i), text="fiyat") for i in range(200)
        ))
        words_llm = FakeLLM(AIMessage(content=json.dumps(
            {"action": "change", "updated_request": changed})))

        quiet = contextlib.redirect_stdout(io.StringIO())
        with (
            quiet,
            patch("core.flight.agent.prepare_flight_request", side_effect=ready_airports),
            patch("core.flight.agent.create_comparison_state", side_effect=setup),
        ):
            factory = lambda workflow: (LocalBrowser, JarvisAgent)
            async with JarvisRouter(agent_llm, factory=factory) as router:
                live = LiveSession(router, words_llm, said.append)

                async def user():
                    try:
                        live.handle_line(FLIGHT)
                        await until(lambda: calls)
                        agent = router.sessions[Workflow.FLIGHT].agent
                        live.handle_line("Enuygun'a da bak")
                        await until(lambda: any("Enuygun eklendi" in m for m in said))
                        self.assertEqual(agent.planned_sources(), ["Pegasus", "Enuygun"])
                        self.assertTrue(
                            agent.research_controller.state.is_domain_allowed("enuygun.com"))
                        live.handle_line("3 kişi olsun")
                        await until(lambda: len(setups) == 2)
                        seen = len(calls)
                        await until(lambda: len(calls) > seen)
                        live.handle_line("iptal")
                        await until(lambda: any("İptal ettim" in m for m in said))
                        self.assertFalse(agent._has_unfinished_research())
                    finally:
                        live.close()

                actions = asyncio.create_task(user())
                await live.work()
                await actions

        self.assertIn("2 yetişkin", setups[0])
        self.assertIn("3 yetişkin", setups[1])
        self.assertIn("Departure: SAW", setups[1])


if __name__ == "__main__":
    unittest.main()
