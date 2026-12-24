"""Human Play画面の配線を、Tkとengineの代役で検証する。"""

import time
import unittest
from collections.abc import Callable
from functools import partial
from itertools import count
from typing import Any
from unittest.mock import Mock, patch

from lisjong_play.gui import GuiUnavailableError, _TkGuiApplication, main
from lisjong_play.gui_bridge import (
    DecisionRequested,
    GuiEvent,
    MatchCompleted,
    ProgressDelivered,
    RoundCompleted,
    SessionFailed,
    SessionFinished,
)
from lisjong_play.gui_progress import GuiProgress
from tests._board_fixtures import (
    action,
    board,
    discard_actions,
    fake_tk,
    pass_action,
    river_tile,
)
from tests.test_overlay_scene import MATCH, result, win


class FakeBridge:
    """worker側を持たないbridge。GUIが返した選択だけを記録する。"""

    def __init__(self) -> None:
        self.incoming: list[GuiEvent] = []
        self.chosen: list[tuple[int, int]] = []
        self.confirmed: list[int] = []
        self.closed = False

    def drain_events(self) -> tuple[GuiEvent, ...]:
        events, self.incoming = tuple(self.incoming), []
        return events

    def choose_action(self, request_id: int, option_index: int) -> None:
        self.chosen.append((request_id, option_index))

    def confirm_round(self, request_id: int) -> None:
        self.confirmed.append(request_id)

    def close(self) -> None:
        self.closed = True


class FakeRoot:
    def __init__(self) -> None:
        self.bindings: dict[str, Callable[[Any], Any]] = {}
        self.focus: Any = None
        self.destroyed = False
        self.scheduled = 0
        self.fullscreen: list[bool] = []

    def bind(self, sequence: str, handler: Callable[[Any], Any]) -> None:
        self.bindings[sequence] = handler

    def after(self, _delay: int, _callback: Callable[[], None]) -> str:
        self.scheduled += 1
        return "job"

    def protocol(self, _name: str, _handler: Callable[[], None]) -> None:
        return None

    def attributes(self, _name: str, value: bool) -> None:
        self.fullscreen.append(value)

    def focus_get(self) -> Any:
        return self.focus

    def destroy(self) -> None:
        self.destroyed = True

    def press(self, sequence: str) -> Any:
        return self.bindings[sequence](Mock())


def variable(value: Any = "") -> Mock:
    """`tk.StringVar` / `BooleanVar`の代役。"""
    holder = Mock()
    holder.get.side_effect = lambda: holder.value
    holder.set.side_effect = lambda new: setattr(holder, "value", new)
    holder.value = value
    return holder


def gui_tk() -> Mock:
    tk = fake_tk()
    tk.StringVar.side_effect = lambda value="": variable(value)
    tk.BooleanVar.side_effect = lambda value=False: variable(value)
    return tk


class GuiEntryPointTest(unittest.TestCase):
    def test_forwards_initial_seed_and_opponent_without_importing_tk_in_test(
        self,
    ) -> None:
        with patch("lisjong_play.gui.launch_gui") as launch:
            exit_code = main(["--seed", "42", "--opponent", "combined"])

        self.assertEqual(0, exit_code)
        launch.assert_called_once_with(seed=42, opponent="combined")

    def test_unavailable_gui_is_human_readable(self) -> None:
        output: list[str] = []
        with patch(
            "lisjong_play.gui.launch_gui",
            side_effect=GuiUnavailableError("no display"),
        ):
            exit_code = main([], error_writer=output.append)

        self.assertEqual(1, exit_code)
        self.assertEqual(["GUIを起動できません: no display"], output)


class ApplicationCase(unittest.TestCase):
    def setUp(self) -> None:
        self.now = 100.0
        self.bridges: list[FakeBridge] = []
        self.root = FakeRoot()

        def bridge() -> FakeBridge:
            self.bridges.append(FakeBridge())
            return self.bridges[-1]

        for target, value in (
            ("lisjong_play.gui.apply_theme", Mock(return_value="TkDefaultFont")),
            ("lisjong_play.gui.GuiSessionBridge", bridge),
            ("lisjong_play.gui.threading.Thread", Mock()),
        ):
            patcher = patch(target, value)
            setattr(self, target.rsplit(".", 1)[1].lower(), patcher.start())
            self.addCleanup(patcher.stop)
        self.messagebox = Mock()
        self.app = _TkGuiApplication(
            self.root,
            tk=gui_tk(),
            ttk=Mock(),
            messagebox=self.messagebox,
            scrolledtext=Mock(),
            seed=7,
            opponent="minimal",
            clock=lambda: self.now,
        )
        self.renderer = self.app._renderer
        self.renderer.canvas.resize(1040, 760)

    @property
    def bridge(self) -> FakeBridge:
        return self.bridges[-1]

    def start(self) -> None:
        self.root.press("<Return>")

    def feed(self, *events: GuiEvent, elapsed: float = 0.0) -> None:
        self.now += elapsed
        self.bridge.incoming.extend(events)
        self.app._poll_events()

    def request(self, request_id: int, *actions: Any, **changes: Any) -> Any:
        value = board(**changes)
        return DecisionRequested(request_id, value, actions or discard_actions(value))

    def river(self, name: str) -> list[str]:
        shown = self.renderer.board
        assert shown is not None
        seat = next(seat for seat in shown.seats if seat.name == name)
        return [cell.tile for cell in seat.river]

    def discard(self, name: str, tile: str) -> ProgressDelivered:
        return ProgressDelivered(
            f"進行: {name} 打 {tile}", GuiProgress("discard", name, tile=tile)
        )

    def log(self) -> list[str]:
        return [
            call.args[1].rstrip()
            for call in self.app._shell.log.widget.insert.call_args_list
            if call.args[1].strip()
        ]


class StartScreenTest(ApplicationCase):
    def test_nothing_runs_until_the_match_is_started(self) -> None:
        self.assertEqual([], self.bridges)
        self.assertTrue(self.renderer.overlay_visible)

    def test_start_uses_the_shown_seed_and_opponent(self) -> None:
        self.root.press("<Right>")
        self.app._seed_var.set(" 12 ")
        self.start()

        kwargs = self.thread.call_args.kwargs["kwargs"]
        self.assertEqual((12, "combined"), (kwargs["seed"], kwargs["opponent"]))
        self.assertTrue(self.thread.call_args.kwargs["daemon"])
        self.assertFalse(self.renderer.overlay_visible)

    def test_a_non_integer_seed_is_refused(self) -> None:
        self.app._seed_var.set("abc")
        self.start()

        self.messagebox.showerror.assert_called_once()
        self.assertEqual([], self.bridges)

    def test_random_changes_only_the_seed_field(self) -> None:
        with patch("lisjong_play.gui.random.randrange", return_value=99):
            self.app._run_command("random_seed")
        self.assertEqual("99", self.app._seed_var.get())
        self.assertEqual([], self.bridges)

    def test_an_unknown_command_fails_closed(self) -> None:
        with self.assertRaises(AssertionError):
            self.app._run_command("does-not-exist")


class DecisionTest(ApplicationCase):
    def setUp(self) -> None:
        super().setUp()
        self.start()

    def test_a_click_answers_the_active_request_with_the_original_index(self) -> None:
        self.feed(self.request(3))
        self.now += 1
        self.app._select_with_pointer(4)

        self.assertEqual([(3, 4)], self.bridge.chosen)
        self.assertEqual((), self.renderer.actions)

    def test_a_second_click_never_answers_twice(self) -> None:
        self.feed(self.request(3))
        self.now += 1
        self.app._select_with_pointer(4)
        self.app._select_with_pointer(5)
        self.assertEqual([(3, 4)], self.bridge.chosen)

    def test_a_click_meant_to_skip_the_animation_is_not_a_discard(self) -> None:
        self.feed(self.request(3))
        self.app._select_with_pointer(4)
        self.assertEqual([], self.bridge.chosen)

    def test_enter_discards_only_an_explicitly_selected_tile(self) -> None:
        self.feed(self.request(3))
        self.root.press("<Return>")
        self.assertEqual([], self.bridge.chosen)

        self.root.press("<Left>")
        self.root.press("<Return>")
        self.assertEqual([(3, 13)], self.bridge.chosen)

    def test_number_and_pass_keys_follow_the_shown_buttons(self) -> None:
        options = (pass_action(0), action(1, title="ポン"), action(2, title="チー"))
        for key, expected in (("<Key-2>", 2), ("<Key-p>", 0)):
            with self.subTest(key=key):
                self.feed(self.request(5, *options, drawn_tile=None))
                self.now += 1
                self.root.press(key)
                self.assertEqual((5, expected), self.bridge.chosen[-1])

    def test_keys_without_a_button_do_nothing(self) -> None:
        self.feed(self.request(5))
        self.now += 1
        for key in ("<Key-1>", "<Key-p>", "<space>", "<Escape>"):
            self.root.press(key)
        self.assertEqual([], self.bridge.chosen)

    def test_typing_in_a_field_never_plays_a_tile(self) -> None:
        self.feed(self.request(5))
        self.root.press("<Left>")
        self.root.focus = Mock(**{"winfo_class.return_value": "TCombobox"})

        self.assertIsNone(self.root.press("<Return>"))
        self.assertEqual([], self.bridge.chosen)

    def test_help_blocks_the_table_until_it_is_closed(self) -> None:
        self.feed(self.request(5, action(0, title="ポン"), pass_action(1)))
        self.now += 1
        self.root.press("<F1>")
        self.root.press("<Key-1>")
        self.assertEqual([], self.bridge.chosen)

        self.root.press("<Escape>")
        self.root.press("<Key-1>")
        self.assertEqual([(5, 0)], self.bridge.chosen)


class AutomationTest(ApplicationCase):
    def setUp(self) -> None:
        super().setUp()
        self.start()

    def test_a_forced_pass_is_answered_before_its_turn_on_screen(self) -> None:
        """engineは待たせず、画面だけを1手ずつ進める。"""
        self.feed(self.request(1, pass_action(0)))
        self.feed(self.discard("P2", "9s"), self.request(2, pass_action(0)))
        self.feed(self.discard("P3", "8s"), self.request(3, pass_action(0)))

        self.assertEqual([(1, 0), (2, 0), (3, 0)], self.bridge.chosen)
        self.assertEqual(["9s"], self.river("P2"))
        self.assertEqual([], self.river("P3"))

    def test_declining_calls_applies_to_the_waiting_choice_too(self) -> None:
        self.feed(self.request(4, action(0, title="ポン"), pass_action(1)))
        self.assertEqual([], self.bridge.chosen)

        self.app._decline_var.set(True)
        self.app._apply_automation()
        self.assertEqual([(4, 1)], self.bridge.chosen)

    def test_a_ron_is_always_left_to_the_player(self) -> None:
        self.app._decline_var.set(True)
        self.feed(self.request(4, action(0, title="ロン", kind="win"), pass_action(1)))
        self.assertEqual([], self.bridge.chosen)

    def test_a_lone_drawn_tile_is_discarded_unless_switched_off(self) -> None:
        only = action(0, style="tsumogiri", kind="discard", tile="3p")
        self.feed(self.request(6, only))
        self.assertEqual([(6, 0)], self.bridge.chosen)

        self.app._drawn_var.set(False)
        self.feed(self.request(7, only), elapsed=5)
        self.assertEqual([(6, 0)], self.bridge.chosen)


class PlaybackTest(ApplicationCase):
    def setUp(self) -> None:
        super().setUp()
        self.start()
        self.feed(self.request(1, pass_action(0)))

    def test_discards_appear_one_at_a_time(self) -> None:
        self.feed(self.discard("P2", "9s"), self.discard("P3", "8s"))
        self.assertEqual((["9s"], []), (self.river("P2"), self.river("P3")))

        self.feed(elapsed=0.1)
        self.assertEqual([], self.river("P3"))

        self.feed(elapsed=1.0)
        self.assertEqual(["8s"], self.river("P3"))

    def test_space_skips_to_the_next_own_choice(self) -> None:
        self.feed(self.discard("P2", "9s"), self.discard("P3", "8s"), self.request(2))
        self.assertIsNone(self.app._request)

        self.root.press("<space>")

        self.assertIsNotNone(self.app._request)
        self.assertEqual([(1, 0)], self.bridge.chosen)

    def test_skipping_ends_with_the_own_choice(self) -> None:
        self.feed(self.discard("P2", "9s"), self.request(2))
        self.root.press("<space>")
        self.now += 1
        self.app._select_with_pointer(0)
        self.feed(self.discard("P2", "8s"), self.discard("P3", "7s"))

        self.assertEqual([], self.river("P3"))

    def test_instant_speed_shows_everything_at_once(self) -> None:
        self.app._speed_var.set("即時")
        self.feed(self.discard("P2", "9s"), self.discard("P3", "8s"))
        self.assertEqual((["9s"], ["8s"]), (self.river("P2"), self.river("P3")))

    def test_the_round_heading_is_logged_before_its_first_events(self) -> None:
        self.feed(RoundCompleted("東1局 終了", 9, result()))
        self.feed(elapsed=5)
        self.now += 1
        self.root.press("<Return>")
        self.feed(self.discard("P2", "9s"))
        self.feed(
            self.request(
                2,
                pass_action(0),
                seats={"right": {"river": (river_tile("9s", latest=True),)}},
                round_label="東2局 0本場",
            ),
            elapsed=5,
        )

        self.assertEqual("── 東2局 0本場 ──", self.log()[-1])
        self.feed(elapsed=5)
        self.assertEqual(["── 東2局 0本場 ──", "P2 打 9s"], self.log()[-2:])


class RoundOpeningTest(ApplicationCase):
    """自分の最初の盤面より前の打牌も、配牌直後の卓から順に見せる。"""

    def setUp(self) -> None:
        super().setUp()
        self.start()
        self.early = (self.discard("P2", "9s"), self.discard("P3", "8s"))
        self.first = self.request(
            1,
            seats={
                "right": {"river": (river_tile("9s"),)},
                "top": {"river": (river_tile("8s", latest=True),)},
            },
        )

    def rivers(self) -> tuple[list[str], list[str]]:
        return self.river("P2"), self.river("P3")

    def test_discards_before_the_first_choice_appear_one_at_a_time(self) -> None:
        self.feed(*self.early)
        self.assertIsNone(self.renderer.board)

        self.feed(self.first)
        self.assertEqual(([], []), self.rivers())
        self.assertIsNone(self.app._request)

        self.feed(elapsed=1.1)
        self.assertEqual((["9s"], []), self.rivers())
        self.feed(elapsed=1.1)
        self.assertEqual((["9s"], ["8s"]), self.rivers())
        self.feed(elapsed=1.1)
        self.assertIsNotNone(self.app._request)
        self.assertEqual(["── 東1局 0本場 ──", "P2 打 9s", "P3 打 8s"], self.log()[-3:])

    def test_space_skips_the_opening_too(self) -> None:
        self.feed(*self.early, self.first)
        self.root.press("<space>")

        self.assertEqual((["9s"], ["8s"]), self.rivers())
        self.assertIsNotNone(self.app._request)

    def test_a_board_that_does_not_match_is_shown_as_it_is(self) -> None:
        self.feed(self.early[0], self.first)
        self.feed(elapsed=5)

        self.assertEqual((["9s"], ["8s"]), self.rivers())
        self.assertIsNotNone(self.app._request)
        self.assertEqual(["── 東1局 0本場 ──", "P2 打 9s"], self.log()[-2:])

    def test_a_round_that_ends_first_keeps_its_own_log(self) -> None:
        self.feed(*self.early, RoundCompleted("東1局 終了", 9, result()))
        self.feed(elapsed=5)
        self.assertEqual(
            [f"── {result().title} ──", "P2 打 9s", "P3 打 8s", "東1局 終了"],
            self.log()[-4:],
        )
        self.now += 1
        self.root.press("<Return>")
        self.feed(self.request(2, round_label="東2局 0本場"), elapsed=5)
        self.assertEqual("── 東2局 0本場 ──", self.log()[-1])


class ResultTest(ApplicationCase):
    def setUp(self) -> None:
        super().setUp()
        self.start()
        self.feed(self.request(1, pass_action(0)))

    def finish_round(self, confirmation: int | None, *wins: Any) -> None:
        self.feed(RoundCompleted("東1局 終了", confirmation, result(*wins)))
        self.feed(elapsed=5)
        self.now += 1

    def test_the_result_waits_for_the_winning_call(self) -> None:
        self.feed(RoundCompleted("東1局 終了", 9, result(win())))
        self.assertFalse(self.renderer.overlay_visible)
        self.assertIn("ロン", self.renderer.canvas.texts())

        self.feed(elapsed=5)
        self.assertTrue(self.renderer.overlay_visible)
        self.assertEqual("東1局 終了", self.log()[-1])

    def test_the_next_round_starts_only_after_confirmation(self) -> None:
        self.finish_round(9)
        self.feed(self.request(2), elapsed=5)
        self.assertEqual([], self.bridge.confirmed)
        self.assertIsNone(self.app._request)

        self.root.press("<Return>")
        self.assertEqual([9], self.bridge.confirmed)
        self.feed()
        self.assertIsNotNone(self.app._request)

    def test_input_meant_to_skip_the_animation_does_not_close_the_result(self) -> None:
        self.feed(RoundCompleted("東1局 終了", 9, result(win())))
        self.feed(elapsed=5)
        self.root.press("<Return>")
        self.app._run_with_pointer("continue")
        self.assertEqual([], self.bridge.confirmed)

        self.now += 1
        self.app._run_with_pointer("continue")
        self.assertEqual([9], self.bridge.confirmed)

    def test_enter_right_after_the_last_round_keeps_the_final_result(self) -> None:
        self.finish_round(None)
        self.root.press("<Return>")
        self.feed(MatchCompleted("最終結果", MATCH), SessionFinished())
        self.root.press("<Return>")
        self.assertEqual(1, len(self.bridges))

        self.now += 1
        self.root.press("<Return>")
        self.assertEqual(2, len(self.bridges))

    def test_confirming_twice_is_harmless(self) -> None:
        self.finish_round(9)
        self.app._run_command("continue")
        self.app._run_command("continue")
        self.assertEqual([9], self.bridge.confirmed)

    def test_the_table_can_be_reviewed_without_confirming(self) -> None:
        self.finish_round(9)
        self.app._run_command("show_table")
        self.assertFalse(self.renderer.overlay_visible)

        self.renderer.canvas.click(3, 3)
        self.assertTrue(self.renderer.overlay_visible)
        self.assertEqual([], self.bridge.confirmed)

    def test_several_winners_are_paged_with_the_arrow_keys(self) -> None:
        self.finish_round(9, win("P1"), win("P3"))
        self.root.press("<Right>")
        self.assertIn("ロン  P3（東家）", self.renderer.canvas.texts())

    def test_the_final_result_stays_after_the_session_ends(self) -> None:
        self.finish_round(None)
        self.root.press("<Return>")
        self.feed(MatchCompleted("最終結果", MATCH), SessionFinished())

        self.assertEqual([], self.bridge.confirmed)
        self.assertIn("あなたは 2位", self.renderer.canvas.texts())
        self.assertTrue(self.bridge.closed)

    def test_a_rematch_reuses_the_played_seed(self) -> None:
        self.finish_round(None)
        self.root.press("<Return>")
        self.feed(MatchCompleted("最終結果", MATCH), SessionFinished())
        self.app._seed_var.set("123")

        self.app._run_command("replay_seed")

        self.assertEqual(7, self.thread.call_args.kwargs["kwargs"]["seed"])
        self.assertEqual(2, len(self.bridges))


class LifecycleTest(ApplicationCase):
    def test_a_failure_is_shown_and_returns_to_the_start_screen(self) -> None:
        self.start()
        self.feed(SessionFailed("RuntimeError: boom"))

        self.assertEqual(
            "RuntimeError: boom", self.messagebox.showerror.call_args.args[1]
        )
        self.assertTrue(self.bridge.closed)
        self.assertTrue(self.app._menu_visible)

    def test_an_unexpected_error_ends_the_match_but_not_the_screen(self) -> None:
        self.start()
        scheduled = self.root.scheduled
        with (
            patch.object(self.renderer, "render_board", side_effect=ValueError("boom")),
            patch("lisjong_play.gui.traceback.print_exc") as trace,
        ):
            self.feed(self.request(1))

        trace.assert_called_once()
        self.assertEqual(
            "ValueError: boom", self.messagebox.showerror.call_args.args[1]
        )
        self.assertTrue(self.bridge.closed)
        self.assertTrue(self.app._menu_visible)
        self.assertEqual(scheduled + 1, self.root.scheduled)

        self.start()
        self.feed(self.request(1))
        self.assertEqual(2, len(self.bridges))
        self.assertIsNotNone(self.app._request)

    def test_an_error_while_skipping_ends_the_match_too(self) -> None:
        """Spaceで進める間に失敗しても、出来事を失ったまま待ち続けない。"""
        self.start()
        self.feed(self.request(1, pass_action(0)))
        self.feed(self.discard("P2", "9s"), self.request(2))
        with (
            patch.object(
                self.app._playback, "snapshot", side_effect=ValueError("boom")
            ),
            patch("lisjong_play.gui.traceback.print_exc") as trace,
        ):
            self.root.press("<space>")

        trace.assert_called_once()
        self.assertEqual(
            "ValueError: boom", self.messagebox.showerror.call_args.args[1]
        )
        self.assertTrue(self.bridge.closed)
        self.assertTrue(self.app._menu_visible)

    def test_an_interrupt_is_not_swallowed(self) -> None:
        self.start()
        with (
            patch.object(self.renderer, "render_board", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.feed(self.request(1))
        self.messagebox.showerror.assert_not_called()

    def test_closing_the_window_stops_the_polling(self) -> None:
        self.start()
        self.messagebox.showerror.side_effect = lambda *_a, **_k: self.app._close()
        scheduled = self.root.scheduled
        self.feed(SessionFailed("RuntimeError: boom"))
        self.assertTrue(self.root.destroyed)
        self.assertEqual(scheduled, self.root.scheduled)

    def test_leaving_needs_confirmation(self) -> None:
        self.start()
        self.messagebox.askyesno.return_value = False
        self.app._leave_session()
        self.assertFalse(self.bridge.closed)

        self.messagebox.askyesno.return_value = True
        self.app._leave_session()
        self.assertTrue(self.bridge.closed)
        self.assertTrue(self.app._menu_visible)

    def test_closing_the_window_releases_the_worker(self) -> None:
        self.start()
        self.app._close()
        self.assertTrue(self.bridge.closed)
        self.assertTrue(self.root.destroyed)

    def test_escape_leaves_fullscreen_without_touching_the_match(self) -> None:
        self.start()
        self.root.press("<F11>")
        self.root.press("<Escape>")
        self.root.press("<Escape>")
        self.assertEqual([True, False], self.root.fullscreen)

    def test_an_unknown_event_fails_closed(self) -> None:
        with self.assertRaises(AssertionError):
            self.app._present(object())  # type: ignore[arg-type]


class WholeMatchTest(unittest.TestCase):
    """実際のworkerとbridgeで、半荘を最後まで画面側から進める。"""

    def test_a_hanchan_reaches_the_final_result(self) -> None:
        root = FakeRoot()
        with patch("lisjong_play.gui.apply_theme", return_value="TkDefaultFont"):
            app = _TkGuiApplication(
                root,
                tk=gui_tk(),
                ttk=Mock(),
                messagebox=Mock(),
                scrolledtext=Mock(),
                seed=4,
                opponent="minimal",
                # 演出や誤操作防止の待ち時間を、実時間では待たない。
                clock=partial(next, count()),
            )
        app._speed_var.set("即時")
        app._start_session()
        self.addCleanup(app._end_session)
        deadline = time.monotonic() + 60
        rounds = decisions = 0
        while app._bridge is not None and time.monotonic() < deadline:
            app._poll_events()
            if app._request is not None:
                decisions += 1
                app._choose_action(app._request.actions[-1].option_index)
            elif app._round_result is not None:
                rounds += 1
                root.press("<Return>")
            else:
                time.sleep(0.0005)

        app._messagebox.showerror.assert_not_called()
        self.assertIsNotNone(app._match_result)
        self.assertGreaterEqual(rounds, 4)
        self.assertGreater(decisions, 40)


if __name__ == "__main__":
    unittest.main()
