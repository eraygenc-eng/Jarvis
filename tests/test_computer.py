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
from PIL import Image, ImageDraw

from core.agent import JarvisAgent
from core.computer import audio, draw, files, media, power, shell, status, svg, windows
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
            asking, {"file_move", "file_rename", "file_delete", "power_change", "powershell_run",
                     "coding_delegate"}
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


class DrawTests(unittest.TestCase):
    AREA = (100, 100, 700, 500)

    def draw(self, program="mspaint", front=lambda: 7, cursor=(50, 50), ink=True, svg=None, area=None):
        """Draw on a picture instead of the real screen."""
        self.events, screen = [], Image.new("RGB", (800, 600), "white")
        position, down = [cursor], [False]

        def move(x, y):
            if down[0] and ink:
                ImageDraw.Draw(screen).line([position[0], (x, y)], fill="black", width=2)
            position[0] = (x, y)

        def button(event, *_):
            self.events.append(event)
            down[0] = event == draw.win32con.MOUSEEVENTF_LEFTDOWN

        capture = MagicMock()
        capture.return_value.capture_region = lambda left, top, width, height: screen.crop(
            (left, top, left + width, top + height))
        window = {"handle": 7, "title": "Adsız - Paint", "program": program}
        with patch.multiple(
            draw, _find=MagicMock(return_value=window), _bring_to_front=MagicMock(return_value=True),
            _canvas=MagicMock(return_value=None if area else self.AREA), _move=move, _take_pencil=MagicMock(),
            ScreenCapture=capture, time=MagicMock(), win32api=MagicMock(
                mouse_event=button, GetCursorPos=lambda: cursor),
            win32gui=MagicMock(GetForegroundWindow=front, GetWindowRect=lambda _: (0, 0, 800, 600)),
        ):
            return draw.draw(
                "Paint", svg or '<path d="M10 10 H90 V90"/><circle cx="50" cy="50" r="10"/>', area)

    def test_every_line_is_checked_on_the_screen(self):
        self.assertEqual(self.draw()["success"], True)
        result = self.draw(ink=False)
        self.assertEqual((result["success"], result["drawn_percent"]), (False, 0))

    def test_shapes_keep_their_form_in_a_wide_canvas(self):
        (corner, _), = draw._to_screen([[[0, 0], [100, 100]]], self.AREA)
        self.assertEqual(corner, (220, 120))

    def test_closed_shapes_hide_what_is_behind_them(self):
        line, box = '<line x1="0" y1="50" x2="100" y2="50"/>', '<rect x="40" y="40" width="20" height="20"/>'
        left, right, _ = svg.outlines(line + box)
        self.assertAlmostEqual(left[-1][0], 40, delta=1)
        self.assertAlmostEqual(right[0][0], 60, delta=1)
        # In front of the box, or behind an open shape, the line stays whole
        for text in (box + line, line + '<path d="M40 40 H60 V60 H40"/>'):
            self.assertIn([(0, 50), (100, 50)], svg.outlines(text))

    def test_path_commands_end_where_they_should(self):
        for path, end in {
            "M10 10 l5 5 h10 v-5": (25, 10), "M10,10 20 20": (20, 20), "M0 5C0 10 10 10 10 5S20 0 20 5": (20, 5),
            "M0 10Q5 20 10 10T20 10": (20, 10), "M10 50A20 20 0 0150 50": (50, 50), "M5 5L9 5L9 9Z": (5, 5),
        }.items():
            x, y = svg.outlines(f"<path d='{path}'/>")[-1][-1]
            self.assertAlmostEqual(x, end[0], msg=path)
            self.assertAlmostEqual(y, end[1], msg=path)
        # Half a circle above its two ends
        self.assertAlmostEqual(min(y for _, y in svg.outlines('<path d="M10 50 A20 20 0 0 1 50 50"/>')[0]), 30, delta=0.5)

    def test_objects_in_different_places_never_overlap(self):
        def box(place, line):
            xs, ys = zip(*draw._to_screen([line], self.AREA, place)[0])
            return min(xs), min(ys), max(xs), max(ys)

        # The same drawing, wide or tall, wherever the model put it on its own square
        for line in ([[0, 40], [100, 60]], [[45, 0], [55, 100]]):
            for places in (("left half", "right half"), ("left third", "middle third", "right third")):
                boxes = [box(place, line) for place in places]
                self.assertTrue(all(a[2] < b[0] for a, b in zip(boxes, boxes[1:])))
                self.assertEqual(len({bottom for *_, bottom in boxes}), 1)
                for corner in ("top left corner", "top right corner"):
                    self.assertLess(box(corner, line)[3], min(top for _, top, *_ in boxes))
        self.assertGreater(box("top right corner", [[0, 0], [9, 9]])[0], 550)

    def test_only_drawing_programs_and_their_own_area(self):
        with self.assertRaises(PermissionError):
            self.draw(program="explorer")
        with self.assertRaises(ValueError):
            self.draw(area=[0, 0, 5000, 400])
        half_written = '<circle cx="50" cy="50" r="9"/> line 8,86 22,86'
        for bad in ("a house", half_written, "circle 33,73 7", '<path d="L 5 5"/>', '<path d="M1 1 C 5"/>', '<line x1="150" x2="200"/>',
                    '<rect transform="scale(2)" width="5" height="5"/>', '<circle r="9999"/>',
                    '<polyline points="%s"/>' % ("1,1 " * 5000)):
            with self.assertRaises(ValueError):
                self.draw(svg=bad)
        self.assertEqual(self.events, [])

    def clear(self, works=True, front=7, program="mspaint"):
        screen, keys = Image.new("RGB", (800, 600), "white"), []
        ImageDraw.Draw(screen).line([(200, 200), (400, 400)], fill="black", width=2)

        def press(*pressed):
            keys.append(pressed)
            if works and keys[-2:] == [("ctrl", "a"), ("delete",)]:
                screen.paste("white", (0, 0, 800, 600))

        capture = MagicMock()
        capture.return_value.capture_region = lambda left, top, width, height: screen.crop(
            (left, top, left + width, top + height))
        with patch.multiple(
            draw, _find=MagicMock(return_value={"handle": 7, "title": "Paint", "program": program}),
            _bring_to_front=MagicMock(return_value=True), _canvas=MagicMock(return_value=self.AREA),
            _move=MagicMock(), ScreenCapture=capture, time=MagicMock(),
            win32api=MagicMock(GetCursorPos=lambda: (50, 50)), pyautogui=MagicMock(hotkey=press),
            win32gui=MagicMock(GetForegroundWindow=lambda: front, GetWindowRect=lambda _: (0, 0, 800, 600)),
        ):
            try:
                return draw.clear("Paint")
            finally:
                self.keys = keys

    def test_clearing_is_checked_on_the_screen(self):
        self.assertTrue(self.clear()["success"])
        self.assertFalse(self.clear(works=False)["success"])

    def test_clearing_never_presses_keys_in_another_window(self):
        for wrong, error in (({"front": 99}, RuntimeError), ({"program": "explorer"}, PermissionError)):
            with self.assertRaises(error):
                self.clear(**wrong)
            self.assertEqual(self.keys, [])

    def test_button_is_released_when_drawing_stops(self):
        calls = iter([7] * 5)
        with self.assertRaises(RuntimeError):
            self.draw(front=lambda: next(calls, 99))
        self.assertEqual(self.events[-1], draw.win32con.MOUSEEVENTF_LEFTUP)
        with self.assertRaises(draw.pyautogui.FailSafeException):
            self.draw(cursor=(0, 0))
        self.assertEqual(self.events, [])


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
