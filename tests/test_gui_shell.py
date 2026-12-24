"""4画面が共有する起動処理・枠・key操作を、Tkの代役で検証する。"""

import unittest
from unittest.mock import Mock

from lisjong_play.gui_shell import (
    GuiUnavailableError,
    TableShell,
    bind_shortcuts,
    choose_font_family,
    open_root,
    typing_in_field,
    window_size,
)


class OpenRootTest(unittest.TestCase):
    def test_a_missing_display_is_reported_as_unavailable(self) -> None:
        tk = Mock(TclError=RuntimeError)
        tk.Tk.side_effect = RuntimeError("no display name")
        with self.assertRaises(GuiUnavailableError):
            open_root(tk, title="x")

    def test_the_window_fits_common_screens(self) -> None:
        for screen in ((1366, 768), (1920, 1080), (3840, 2160)):
            with self.subTest(screen=screen):
                width, height = window_size(*screen)
                self.assertLessEqual(width, screen[0])
                self.assertLessEqual(height, screen[1])
                self.assertGreaterEqual(width, 1000)
                self.assertGreaterEqual(height, 620)

    def test_a_scaled_screen_gets_a_proportionally_larger_window(self) -> None:
        self.assertEqual((2640, 1720), window_size(3840, 2160, 2.0))
        # 拡大表示しても、画面からはみ出す大きさでは開かない。
        self.assertEqual((1860, 970), window_size(1920, 1080, 1.5))

    def test_known_japanese_fonts_are_preferred_in_order(self) -> None:
        self.assertEqual("Meiryo", choose_font_family(("Arial", "IPAGothic", "Meiryo")))
        self.assertEqual("TkDefaultFont", choose_font_family(("Arial",)))


class ShortcutTest(unittest.TestCase):
    def bound(self, *, blocked: bool):
        root, called = Mock(), []
        bind_shortcuts(
            root, {"<space>": lambda: called.append(True)}, blocked=lambda: blocked
        )
        return root.bind.call_args.args[1], called

    def test_a_handled_key_is_not_passed_on(self) -> None:
        handler, called = self.bound(blocked=False)
        self.assertEqual("break", handler(Mock()))
        self.assertEqual([True], called)

    def test_a_blocked_key_keeps_its_normal_meaning(self) -> None:
        handler, called = self.bound(blocked=True)
        self.assertIsNone(handler(Mock()))
        self.assertEqual([], called)

    def test_letters_also_work_with_caps_lock(self) -> None:
        root = Mock()
        bind_shortcuts(
            root, {"<Key-l>": Mock(), "<Key-1>": Mock()}, blocked=lambda: False
        )
        self.assertEqual(
            ["<Key-l>", "<Key-L>", "<Key-1>"],
            [call.args[0] for call in root.bind.call_args_list],
        )

    def test_only_input_fields_block_shortcuts(self) -> None:
        for name, expected in (
            ("TEntry", True),
            ("TCombobox", True),
            ("Canvas", False),
        ):
            with self.subTest(name=name):
                root = Mock()
                root.focus_get.return_value.winfo_class.return_value = name
                self.assertIs(expected, typing_in_field(root))

        self.assertFalse(typing_in_field(Mock(**{"focus_get.return_value": None})))
        # comboboxの一覧を開いている間、tkinterのfocus_getはKeyErrorになる。
        self.assertTrue(
            typing_in_field(Mock(**{"focus_get.side_effect": KeyError("popdown")}))
        )


class TableShellTest(unittest.TestCase):
    def test_side_panel_and_fullscreen_toggle_independently(self) -> None:
        root = Mock()
        shell = TableShell(root, ttk=Mock(), scrolledtext=Mock(), side_title="記録")

        shell.toggle_side()
        self.assertFalse(shell.side_visible)
        shell.side.grid_remove.assert_called_once_with()

        self.assertFalse(shell.leave_fullscreen())
        shell.toggle_fullscreen()
        self.assertTrue(shell.leave_fullscreen())
        self.assertEqual(
            [("-fullscreen", True), ("-fullscreen", False)],
            [call.args for call in root.attributes.call_args_list],
        )


if __name__ == "__main__":
    unittest.main()
