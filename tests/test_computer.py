"""Offline tests. No sound, window, setting or real user file is changed."""
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

if sys.platform != "win32":
    raise unittest.SkipTest("Computer control needs Windows.")

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, SystemMessage

from core.agent import JarvisAgent
from core.computer import audio, files, media, power, shell, status, windows
from core.computer.middleware import COMPUTER_PROMPT, ComputerMiddleware
from core.computer.tools import COMPUTER_TOOLS, audio_set_volume, computer_status, settings_open
from core.context import RequestContext
from core.live.progress import _TOOLS, changes_something
from core.live.session import show_arguments
from core.research.evidence import ObservationStore
from core.security.policy import TOOL_PERMISSIONS, SecurityAction, evaluate_tool_call


NAMES = {tool.name for tool in COMPUTER_TOOLS}


class PermissionTests(unittest.TestCase):
    def test_every_tool_has_a_permission_and_a_description(self):
        self.assertLessEqual(NAMES, set(TOOL_PERMISSIONS))
        self.assertLessEqual(NAMES, set(_TOOLS))

    def test_only_risky_tools_ask(self):
        asking = {
            name for name in NAMES - {"file_open"}
            if evaluate_tool_call(name, {}).action == SecurityAction.CONFIRM
        }
        self.assertEqual(
            asking, {"file_move", "file_rename", "file_delete", "power_change", "powershell_run"}
        )

    def test_opening_a_program_asks(self):
        for path, action in (
            ("C:/x/rapor.pdf", SecurityAction.ALLOW), ("Desktop/foto.JPG", SecurityAction.ALLOW),
            ("C:/x/kur.exe", SecurityAction.CONFIRM), ("C:/x/a.pdf.LNK", SecurityAction.CONFIRM),
            ("C:/x/kur.exe. ", SecurityAction.CONFIRM), ("rapor.pdf", SecurityAction.CONFIRM),
            (None, SecurityAction.CONFIRM),
        ):
            with self.subTest(path=path):
                self.assertEqual(evaluate_tool_call("file_open", {"path": path}).action, action)

    def test_confirmation_shows_the_whole_command(self):
        shown = show_arguments({"command": "dir C:\\Users\r\ndel x\x1b[2K\u202e"})
        self.assertEqual(shown, "command: dir C:\\Users\n      del x<U+001B>[2K<U+202E>")

    def test_reading_is_not_an_action(self):
        self.assertFalse(changes_something("audio_read"))
        self.assertTrue(changes_something("file_move"))


class FileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        # Windows itself is never asked to delete anything in these tests
        deleting = patch.object(files.shell, "SHFileOperation")
        self.delete = deleting.start()
        self.addCleanup(deleting.stop)

    def file(self, name, text="x"):
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_secret_files_are_never_touched(self):
        for name in (".env", ".env.local", "prod.env", "Şifrelerim.txt", "PAROLA.docx", "passwords.csv",
                     "kasa.kdbx", "id_rsa", "server.pem", "api_key.txt", "credentials.json"):
            path = self.file(name)
            with self.subTest(name=name), patch.object(files.os, "startfile") as start:
                self.assertEqual(files.search(path.stem.strip("."), str(self.root))["found"], 0)
                for use in (files.open_path, files.recycle, lambda p: files.move(p, str(self.root)),
                            lambda p: files.rename(p, "a.txt")):
                    with self.assertRaises(PermissionError):
                        use(str(path))
                start.assert_not_called()
            self.assertTrue(path.exists())
        self.delete.assert_not_called()

    def test_normal_names_are_not_secret(self):
        for name in ("fatura.pdf", "keyboard.txt", "monkey.png", "Ödev.docx", "environment.md"):
            self.assertFalse(files.is_secret(Path("C:/x") / name), name)

    def test_important_folders_are_protected(self):
        home = Path.home()
        for path in ("C:\\", os.environ["SystemRoot"], os.environ["SystemRoot"] + "\\notepad.exe",
                     str(home), str(home.parent), "Desktop", "İndirilenler", str(files.PROJECT),
                     str(files.PROJECT.parent)):
            with self.subTest(path=path), self.assertRaises(PermissionError):
                files.recycle(path)
        self.delete.assert_not_called()

    def test_unclear_paths_are_refused(self):
        for path in ("", "notlar.txt", "C:/a/../b", "\\\\server\\x", "C:/a.txt:gizli", "C:a.txt"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                files.resolve(path)
        self.assertEqual(files.resolve("Masaüstü/a.txt"), files.known_folder("desktop") / "a.txt")

    def test_search_create_rename_and_move(self):
        self.file("Elektrik FATURASI.pdf")
        self.assertEqual(files.search("fatura elektrik", str(self.root))["found"], 1)
        target = self.root / "Ev" / "2026"
        files.create_folder(str(target))
        files.rename(str(self.root / "Elektrik FATURASI.pdf"), "Aralık.pdf")
        files.move(str(self.root / "Aralık.pdf"), str(target))
        self.assertTrue((target / "Aralık.pdf").exists())
        with self.assertRaises(ValueError):
            files.move(str(self.root / "Ev"), str(target))
        with self.assertRaises(ValueError):
            files.rename(str(target / "Aralık.pdf"), "..\\x.pdf")

    def test_nothing_is_overwritten(self):
        self.file("a.txt", "bir")
        self.file("b.txt", "iki")
        folder = self.root / "k"
        folder.mkdir()
        (folder / "a.txt").write_text("eski", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            files.rename(str(self.root / "a.txt"), "b.txt")
        with self.assertRaises(FileExistsError):
            files.move(str(self.root / "a.txt"), str(folder))
        self.assertEqual((folder / "a.txt").read_text(encoding="utf-8"), "eski")
        files.rename(str(self.root / "a.txt"), "A.txt")
        self.assertIn("A.txt", os.listdir(self.root))

    def test_delete_uses_the_recycle_bin(self):
        path = self.file("eski.txt")
        # Stand in for Windows and take the file away
        self.delete.side_effect = lambda call: (path.rename(self.root / "bin"), (0, False))[1]
        self.assertTrue(files.recycle(str(path))["success"])
        flags = self.delete.call_args.args[0][4]
        self.assertTrue(flags & files.shellcon.FOF_ALLOWUNDO)
        self.assertTrue(flags & files.shellcon.FOF_WANTNUKEWARNING)

    def test_failed_delete_is_not_called_a_success(self):
        path = self.file("acik.txt")
        self.delete.side_effect = lambda call: (0, True)
        with self.assertRaises(OSError):
            files.recycle(str(path))

    def test_drive_without_recycle_bin_is_refused(self):
        path = self.file("usb.txt")
        with patch.object(files.win32file, "GetDriveType", return_value=files.win32con.DRIVE_REMOVABLE):
            with self.assertRaises(PermissionError):
                files.recycle(str(path))
        self.delete.assert_not_called()


class ControlTests(unittest.TestCase):
    def test_volume_stays_between_0_and_100(self):
        volume = MagicMock()
        volume.GetMasterVolumeLevelScalar.return_value = 0.95
        volume.GetMute.return_value = 0
        with patch.object(audio, "_activate", return_value=volume):
            audio.set_volume(change=20)
            self.assertEqual(volume.SetMasterVolumeLevelScalar.call_args.args[0], 1)
            audio.set_volume(level=40)
            self.assertEqual(volume.SetMasterVolumeLevelScalar.call_args.args[0], 0.4)
        for values in ({}, {"level": 5, "change": 5}):
            with self.assertRaises(ValueError):
                audio.set_volume(**values)

    def test_only_the_named_program_changes(self):
        spotify, chrome = MagicMock(), MagicMock()
        for volume in (spotify, chrome):
            volume.GetMasterVolume.return_value = 1.0
            volume.GetMute.return_value = 0
        with patch.object(audio, "_sessions", return_value=[("spotify", spotify), ("chrome", chrome)]):
            audio.set_volume(level=30, application="Spotify")
            audio.set_mute(True, "Google Chrome")
            with self.assertRaises(ValueError):
                audio.set_volume(level=30, application="Winamp")
        spotify.SetMasterVolume.assert_called_once_with(0.3, None)
        spotify.SetMute.assert_not_called()
        chrome.SetMute.assert_called_once_with(True, None)

    def test_player_answers_are_read(self):
        state = {"player": "SpotifyAB.X!Spotify", "status": "Paused", "title": "a", "artist": "b",
                 "album": "c", "accepted": False}
        with patch.object(media, "run_powershell", return_value={"success": True, "output": json.dumps(state)}):
            result = media.control("pause")
        self.assertEqual((result["player"], result["success"]), ("Spotify", False))
        with patch.object(media, "run_powershell", return_value={"success": True, "output": '{"player":null}'}):
            with self.assertRaises(ValueError):
                media.now_playing()

    def test_connection_type_and_wifi_name(self):
        def connection(kind):
            network = MagicMock()
            network.GetBestInterface.return_value = 0

            def fill(pointer):
                pointer._obj.type = kind
                return 0

            network.GetIfEntry.side_effect = fill
            with patch.object(status.ctypes, "WinDLL", return_value=network), \
                    patch.object(status, "run_powershell", return_value={"output": "Ev"}):
                return status._connection("1.1.1.1")

        self.assertEqual(connection(6), {"connection": "ethernet cable"})
        self.assertEqual(connection(71), {"connection": "wi-fi", "wifi_name": "Ev"})
        self.assertIn("VPN", connection(53)["connection"])

    def test_window_choice(self):
        opened = [
            {"handle": 1, "title": "Jarvis notları - Chrome", "program": "chrome"},
            {"handle": 2, "title": "a.txt - Not Defteri", "program": "notepad"},
            {"handle": 3, "title": "Haberler - Chrome", "program": "chrome"},
        ]
        with patch.object(windows, "_windows", return_value=opened):
            self.assertEqual(windows._find("Notepad")["handle"], 2)
            self.assertEqual(windows._find("HABERLER")["handle"], 3)
            self.assertEqual(windows._find("Chrome")["handle"], 1)
            self.assertEqual(windows._find("Chrome", exclude=1)["handle"], 3)
            for name in ("Excel", ""):
                with self.assertRaises(ValueError):
                    windows._find(name)

    def test_model_can_only_use_known_values(self):
        for tool, arguments in (
            (audio_set_volume, {"level": 150}), (settings_open, {"page": "x&calc"}),
            (computer_status, {"parts": ["wifi"]}),
        ):
            with self.assertRaises(Exception):
                tool.invoke(arguments)

    def test_shutdown_never_forces_programs_to_close(self):
        with patch.object(power.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run:
            for action in ("shutdown", "restart", "sign_out"):
                power.change_power(action)
                self.assertNotIn("/f", run.call_args.args[0])
                # Windows forces programs to close when the delay is above zero
                self.assertNotRegex(" ".join(run.call_args.args[0]), r"/t [1-9]")

    def test_powershell_output_errors_and_secrets(self):
        with patch.dict(os.environ, {"TEST_API_KEY": "gizli"}):
            result = shell.run_powershell("'İğüş'; \"[$env:TEST_API_KEY]\"; throw 'Bozuk <b>'")
        self.assertFalse(result["success"])
        self.assertEqual(result["output"].split(), ["İğüş", "[]"])
        self.assertIn("Bozuk <b>", result["errors"])
        self.assertNotIn("CLIXML", result["errors"])
        self.assertIn("Stopped", shell.run_powershell("Start-Sleep 20", timeout=1)["error"])


class MiddlewareTests(unittest.IsolatedAsyncioTestCase):
    async def visible(self, message, research=False):
        context = RequestContext(user_message=message, research_active=research)
        request = MagicMock(
            tools=[SimpleNamespace(name="browser_click"), *COMPUTER_TOOLS],
            system_message=SystemMessage(content="base"), runtime=SimpleNamespace(context=context),
        )
        seen = {}
        request.override = lambda **changes: SimpleNamespace(**{
            "tools": request.tools, "system_message": request.system_message, **changes})

        async def handler(changed):
            seen.update(tools={t.name for t in changed.tools}, prompt=changed.system_message.text)

        await ComputerMiddleware().awrap_model_call(request, handler)
        return seen

    async def test_searches_keep_their_old_tools_and_prompt(self):
        for message, research in (
            ("En ucuz iPhone'u bul", True), ("İstanbul Frankfurt uçak bileti al", False),
            ("Booking'de otel aç", False),
        ):
            seen = await self.visible(message, research)
            self.assertEqual(seen, {"tools": {"browser_click"}, "prompt": "base"}, message)
        seen = await self.visible("Ses seviyesine bak")
        self.assertLessEqual(NAMES, seen["tools"])
        self.assertEqual(seen["prompt"], "base" + COMPUTER_PROMPT)

    async def call(self, name, message, research=False):
        request = SimpleNamespace(
            tool_call={"name": name, "args": {}, "id": "1"},
            runtime=SimpleNamespace(context=RequestContext(user_message=message, research_active=research)),
        )

        async def handler(_):
            return "ran"

        return await ComputerMiddleware().awrap_tool_call(request, handler)

    async def test_clipboard_is_read_only_on_request(self):
        for message in ("Panodaki metni oku", "Kopyaladığım yazıyı özetle", "read my clipboard"):
            self.assertEqual(await self.call("clipboard_read", message), "ran", message)
        for message in ("Ses seviyesine bak", "Panorama fotoğrafını bul"):
            result = await self.call("clipboard_read", message)
            self.assertIn("SKIPPED", result.content, message)

    async def test_agent_reads_the_volume_without_a_screenshot(self):
        class Model(FakeMessagesListChatModel):
            def bind_tools(self, tools, **kwargs):
                return self

        def agent(*steps):
            model = Model(responses=list(steps))
            llm = SimpleNamespace(get_model=lambda: model, get_fallback_model=lambda: model)
            return JarvisAgent(llm, [], observation_store=ObservationStore())

        def call(name, **arguments):
            return AIMessage(content="", tool_calls=[{"name": name, "args": arguments, "id": "1"}])

        with patch.object(audio, "read_volume", return_value={"speaker": {"volume": 75}}) as read:
            answer = await agent(call("audio_read"), AIMessage(content="%75")).run("Ses seviyesine bak")
        read.assert_called_once()
        self.assertEqual(answer, "%75")

        # Without a user who can answer, a command never runs
        with patch.object(shell, "run_powershell") as run:
            await agent(call("powershell_run", command="dir"), AIMessage(content="x")).run(
                "Klasörü göster", interactive=False)
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
