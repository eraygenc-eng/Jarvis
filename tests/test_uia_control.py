import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

if sys.platform != "win32":
    raise unittest.SkipTest("Windows UI Automation needs Windows.")

from core.security.policy import SecurityAction, evaluate_tool_call
from core.tools import desktop_control, uia_control
from core.tools.uia_control import UiElement, choose_target
from core.tools.uia_tools import desktop_click_elements, desktop_list_elements


def element(name, kind="ButtonControl", enabled=True, path=()):
    return UiElement(
        name=name, type=kind, center=(10, 10), enabled=enabled, path=path
    )


class ChooseTargetTests(unittest.TestCase):
    def test_single_match_ignores_case(self):
        target, error = choose_target([element("Kaydet"), element("Kapat")], "kaydet")
        self.assertIsNone(error)
        self.assertEqual(target.name, "Kaydet")

    def test_partial_name_is_not_a_match(self):
        self.assertEqual(
            choose_target([element("Farklı Kaydet")], "Kaydet"),
            (None, "element_not_found"),
        )

    def test_two_matches_are_never_guessed(self):
        self.assertEqual(
            choose_target([element("Kaydet"), element("Kaydet")], "Kaydet"),
            (None, "element_ambiguous"),
        )

    def test_label_inside_button_is_not_a_second_match(self):
        target, error = choose_target(
            [element("Kaydet"), element("Kaydet", "TextControl")], "Kaydet"
        )
        self.assertIsNone(error)
        self.assertEqual(target.type, "ButtonControl")

    def test_menu_item_wins_over_the_button_inside_it(self):
        target, error = choose_target(
            [
                element("Dosya", "MenuItemControl", path=(1, 2)),
                element("Dosya", path=(1, 2, 3)),
            ],
            "Dosya",
        )
        self.assertIsNone(error)
        self.assertEqual(target.type, "MenuItemControl")

    def test_button_wins_over_the_list_item_around_it(self):
        target, error = choose_target(
            [
                element("Çizgi", "ListItemControl", path=(1, 2)),
                element("Çizgi", path=(1, 2, 3)),
            ],
            "Çizgi",
        )
        self.assertIsNone(error)
        self.assertEqual(target.type, "ButtonControl")

    def test_same_name_in_different_places_stays_ambiguous(self):
        self.assertEqual(
            choose_target(
                [element("Sil", path=(1, 2)), element("Sil", path=(1, 3, 4))],
                "Sil",
            ),
            (None, "element_ambiguous"),
        )

    def test_disabled_element_is_rejected(self):
        self.assertEqual(
            choose_target([element("Kaydet", enabled=False)], "Kaydet"),
            (None, "element_disabled"),
        )


class SafetyTests(unittest.TestCase):
    def decide(self, names, purpose="Hesap yapmak"):
        return evaluate_tool_call(
            "desktop_click_elements",
            {"window_title": "x", "names": names, "purpose": purpose},
        ).action

    def test_harmless_names_are_allowed(self):
        self.assertEqual(self.decide(["Beş", "Artı", "Eşittir"]), SecurityAction.ALLOW)

    def test_real_name_counts_even_if_the_purpose_looks_harmless(self):
        for name in ("Sil", "GÖNDER", "İptal", "KALDIR", "Kaldır", "Evet",
                     "Geri Dönüşüm Kutusu'nu Boşalt", "Satın al"):
            with self.subTest(name=name):
                self.assertEqual(self.decide(["Dosya", name]), SecurityAction.CONFIRM)

    def test_missing_purpose_or_names_need_confirmation(self):
        self.assertEqual(self.decide(["Beş"], purpose=""), SecurityAction.CONFIRM)
        self.assertEqual(self.decide([]), SecurityAction.CONFIRM)
        self.assertEqual(self.decide("Sil"), SecurityAction.CONFIRM)


class ToolTests(unittest.TestCase):
    def click(self, results, names):
        from core.tools.uia_tools import desktop_click_elements
        with patch.object(uia_control, "click_element", side_effect=results) as press:
            result = desktop_click_elements.invoke(
                {"window_title": "x", "names": names, "purpose": "test"}
            )
        return result, press.call_count

    def test_stops_at_the_first_failed_step(self):
        result, calls = self.click(
            [{"success": True}, {"success": False, "error": "element_not_found"}],
            ["Bir", "Yok", "Üç"],
        )
        self.assertFalse(result["success"])
        self.assertEqual(calls, 2)
        self.assertIn("desktop_inspect_screen", result["hint"])

    def test_too_many_steps_press_nothing(self):
        result, calls = self.click([], ["Bir"] * 11)
        self.assertFalse(result["success"])
        self.assertEqual(calls, 0)

    def test_email_addresses_are_hidden_from_the_model(self):
        result, _ = self.click(
            [{"success": True, "new_elements": ["Ad Soyad kisi@example.com"]}], ["Hesaplar"]
        )
        self.assertNotIn("kisi@example.com", str(result))


class NoNamesTests(unittest.TestCase):
    def use(self, tool, elements, **arguments):
        window = SimpleNamespace(Name="Discord")
        with patch.object(uia_control, "find_window", return_value=(window, None)), \
                patch.object(uia_control, "scan_window", return_value=elements), \
                patch.object(uia_control.time, "sleep"):
            return tool.invoke({"window_title": "Discord", **arguments})

    def test_app_without_names_is_reported_at_once(self):
        only_frame = [element("Discord", "PaneControl")]
        for result in (
            self.use(desktop_list_elements, only_frame),
            self.use(desktop_click_elements, only_frame, names=["Sunucu"], purpose="test"),
        ):
            self.assertFalse(result["success"])
            self.assertIn("names_not_available", str(result))
            self.assertIn("search shortcut", result["hint"])

    def test_one_missing_name_is_not_an_app_without_names(self):
        result = self.use(
            desktop_click_elements, [element("Kaydet")], names=["Sunucu"], purpose="test")
        self.assertIn("element_not_found", str(result))


class CoordinateTests(unittest.TestCase):
    def test_all_clicks_reject_points_outside_the_screen(self):
        with patch.object(desktop_control, "pyautogui") as gui:
            gui.size.return_value = (1920, 1080)
            for click in (
                desktop_control.click_mouse,
                desktop_control.double_click,
                desktop_control.right_click,
            ):
                with self.subTest(click=click.__name__):
                    with self.assertRaises(ValueError):
                        click(5000, 10)
            gui.click.assert_not_called()
            gui.doubleClick.assert_not_called()
            gui.rightClick.assert_not_called()


if __name__ == "__main__":
    unittest.main()
