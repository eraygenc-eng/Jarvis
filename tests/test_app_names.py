import unittest
from unittest.mock import patch

from core.tools import close_application as closing
from core.tools import open_application as opening
from core.tools.app_names import all_names


class NameTests(unittest.TestCase):
    def test_both_languages_are_known(self):
        self.assertIn("Hesap Makinesi", all_names("calculator"))
        self.assertIn("Notepad", all_names("NOT DEFTERİ"))
        self.assertIn("Settings", all_names("ayarlar"))

    def test_unknown_name_is_unchanged(self):
        self.assertEqual(all_names("Spotify"), ["Spotify"])


class OpenTests(unittest.TestCase):
    def test_exact_name_in_other_language_beats_a_similar_name(self):
        names = all_names("Calculator")
        self.assertEqual(opening._best_score(names, "Hesap Makinesi"), 100)
        self.assertLess(opening._best_score(names, "Calculator Plus"), 100)

    def test_similar_shortcut_does_not_win_over_the_exact_app(self):
        app = {"Name": "Hesap Makinesi", "AppID": "calc!App"}
        with (
            patch.object(opening.platform, "system", return_value="Windows"),
            patch.object(opening, "_find_in_path", return_value=None),
            patch.object(opening, "_find_start_menu_shortcut", return_value=("x.lnk", 90)),
            patch.object(opening, "_find_windows_app", return_value=(app, 100)),
            patch.object(opening.subprocess, "Popen") as start,
        ):
            result = opening.open_application.invoke({"application_name": "Calculator"})
        self.assertEqual(result, "Opened Hesap Makinesi.")
        self.assertIn("calc!App", start.call_args.args[0][1])


class CloseTests(unittest.TestCase):
    def find(self, name, *running):
        with patch.object(closing, "_get_running_processes", return_value=list(running)):
            return closing._find_process(name)

    def test_turkish_and_english_names_find_the_process(self):
        for name in ("Hesap Makinesi", "Calculator"):
            self.assertEqual(self.find(name, "Code.exe", "CalculatorApp.exe"), "CalculatorApp.exe")

    def test_similar_program_is_not_closed(self):
        self.assertIsNone(self.find("VS Code", "codex.exe"))
        self.assertIsNone(self.find("Notion", "Motion.exe"))

    def test_windows_shell_is_never_closed(self):
        self.assertIsNone(self.find("Dosya Gezgini", "explorer.exe"))
        self.assertIsNone(self.find("explorer.exe", "explorer.exe"))


if __name__ == "__main__":
    unittest.main()
