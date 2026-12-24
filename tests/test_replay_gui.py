import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from lisjong_play.gui import GuiUnavailableError
from lisjong_play.replay_controller import BASE_FRAME_INTERVAL_MS
from lisjong_play.replay_gui import (
    _REJECTED_MESSAGE,
    VIEWPOINTS,
    _TkReplayApplication,
    main,
)
from lisjong_play.replay_source import ReplayLoadError, load_replay_timeline
from tests._replay_fixtures import save_fixture_record
from tests.test_gui import FakeRoot, gui_tk


def _timeline():
    directory = tempfile.TemporaryDirectory()
    path = Path(directory.name) / "record"
    save_fixture_record(path)
    timeline = load_replay_timeline(path)
    directory.cleanup()
    return timeline


class _TimerRoot(FakeRoot):
    """`after` / `after_cancel`のcall順も記録するTk root double。"""

    def __init__(self) -> None:
        super().__init__()
        self.scheduled: list[tuple[int, object]] = []
        self.cancelled: list[str] = []
        self.protocol_handler = None

    def protocol(self, _name, handler):
        self.protocol_handler = handler

    def after(self, delay, callback):
        self.scheduled.append((delay, callback))
        return f"job-{len(self.scheduled)}"

    def after_cancel(self, job):
        self.cancelled.append(job)


def _application(
    *, timeline_loader=None, initial_path=None
) -> tuple[_TkReplayApplication, _TimerRoot]:
    root = _TimerRoot()
    with patch("lisjong_play.replay_gui.apply_theme", return_value="TkDefaultFont"):
        application = _TkReplayApplication(
            root,
            tk=gui_tk(),
            ttk=Mock(),
            messagebox=Mock(),
            scrolledtext=Mock(),
            filedialog=Mock(),
            initial_path=initial_path,
            timeline_loader=timeline_loader or (lambda _path: _timeline()),
        )
    application._board_renderer.canvas.resize(1040, 760)
    return application, root


def _texts(application: _TkReplayApplication) -> list[str]:
    return application._board_renderer.canvas.texts()


class ReplayEntryPointTest(unittest.TestCase):
    def test_forwards_the_optional_record_path(self) -> None:
        with patch("lisjong_play.replay_gui.launch_replay_gui") as launch:
            self.assertEqual(0, main(["/records/one"]))
        launch.assert_called_once_with(path="/records/one")

    def test_path_is_optional(self) -> None:
        with patch("lisjong_play.replay_gui.launch_replay_gui") as launch:
            self.assertEqual(0, main([]))
        launch.assert_called_once_with(path=None)

    def test_unavailable_gui_is_human_readable(self) -> None:
        output: list[str] = []
        with patch(
            "lisjong_play.replay_gui.launch_replay_gui",
            side_effect=GuiUnavailableError("no display"),
        ):
            exit_code = main([], error_writer=output.append)

        self.assertEqual(1, exit_code)
        self.assertEqual(1, len(output))
        self.assertIn("no display", output[0])


class ReplayOpenBoundaryTest(unittest.TestCase):
    def test_rejected_record_is_not_shown_as_a_partial_replay(self) -> None:
        def failing_loader(_path):
            raise ReplayLoadError("corrupt record")

        application, _root = _application(
            timeline_loader=failing_loader, initial_path="/records/bad"
        )

        self.assertIsNone(application._controller)
        application._messagebox.showerror.assert_called_once()
        self.assertIn(
            "corrupt record", application._messagebox.showerror.call_args.args[1]
        )

    def test_opening_a_valid_record_enables_navigation(self) -> None:
        application, _root = _application(initial_path="/records/good")

        self.assertIsNotNone(application._controller)
        self.assertEqual(0, application._controller.index)

    def test_rejecting_a_record_clears_the_previous_board(self) -> None:
        """rejectされたrecordが直前のrecordの盤面を残したまま見えないこと。"""
        application, _root = _application(initial_path="/records/good")
        self.assertIsNotNone(application._board_renderer.board)

        def failing_loader(_path):
            raise ReplayLoadError("corrupt record")

        application._load_timeline = failing_loader
        application._open_path("/records/bad")

        self.assertIsNone(application._controller)
        self.assertIsNone(application._board_renderer.board)
        self.assertEqual([_REJECTED_MESSAGE], _texts(application))

    def test_the_empty_window_asks_for_a_record(self) -> None:
        application, _root = _application()
        self.assertEqual(["牌譜を開いてください。"], _texts(application))

    def test_cancelled_file_dialog_leaves_state_untouched(self) -> None:
        application, _root = _application()
        application._filedialog.askdirectory.return_value = ""

        application._choose_record()

        self.assertIsNone(application._controller)


class ReplayPlaybackLifecycleTest(unittest.TestCase):
    """auto-play timerはTk main threadの`after`だけで駆動し、確実にcancelされる。"""

    def test_play_schedules_a_single_timer_at_the_current_speed(self) -> None:
        application, root = _application(initial_path="/records/good")

        application._toggle_playback()

        self.assertTrue(application._controller.playing)
        self.assertEqual(1, len(root.scheduled))
        self.assertEqual(BASE_FRAME_INTERVAL_MS, root.scheduled[0][0])
        self.assertIsNotNone(application._playback_job)

    def test_pause_cancels_the_pending_timer(self) -> None:
        application, root = _application(initial_path="/records/good")
        application._toggle_playback()
        job = application._playback_job

        application._toggle_playback()

        self.assertFalse(application._controller.playing)
        self.assertIsNone(application._playback_job)
        self.assertEqual([job], root.cancelled)

    def test_each_tick_schedules_at_most_one_successor(self) -> None:
        application, root = _application(initial_path="/records/good")
        application._toggle_playback()

        _delay, callback = root.scheduled[-1]
        callback()

        self.assertEqual(1, application._controller.index)
        self.assertEqual(2, len(root.scheduled))
        self.assertEqual([], root.cancelled)

    def test_playback_stops_scheduling_at_the_end_boundary(self) -> None:
        application, root = _application(initial_path="/records/good")
        application._toggle_playback()
        for _ in range(10):
            if not application._controller.playing:
                break
            root.scheduled[-1][1]()

        self.assertFalse(application._controller.playing)
        self.assertIsNone(application._playback_job)
        self.assertEqual(3, application._controller.index)

    def test_manual_navigation_stops_playback_and_cancels_the_timer(self) -> None:
        application, root = _application(initial_path="/records/good")
        application._toggle_playback()
        job = application._playback_job

        application._to_next()

        self.assertFalse(application._controller.playing)
        self.assertIsNone(application._playback_job)
        self.assertEqual([job], root.cancelled)
        self.assertEqual(1, application._controller.index)

    def test_rapid_navigation_never_leaves_more_than_one_pending_timer(self) -> None:
        application, root = _application(initial_path="/records/good")
        for _ in range(5):
            application._toggle_playback()
            application._to_next()
            application._to_previous()
            application._to_next_round()
            application._to_previous_round()

        self.assertIsNone(application._playback_job)
        self.assertFalse(application._controller.playing)

    def test_speed_change_reschedules_without_leaking_the_old_timer(self) -> None:
        application, root = _application(initial_path="/records/good")
        application._toggle_playback()
        first = application._playback_job
        application._speed_var.set("4.0")

        application._apply_speed()

        self.assertEqual([first], root.cancelled)
        self.assertEqual(4.0, application._controller.speed)
        self.assertEqual(BASE_FRAME_INTERVAL_MS // 4, root.scheduled[-1][0])

    def test_choosing_a_speed_returns_the_keyboard_to_the_table(self) -> None:
        application, _root = _application(initial_path="/records/good")
        canvas = application._board_renderer.canvas
        with patch.object(canvas, "focus_set") as focus_set:
            application._apply_speed()
        focus_set.assert_called_once_with()

    def test_unsupported_speed_selection_is_reverted(self) -> None:
        application, _root = _application(initial_path="/records/good")
        application._speed_var.set("9.0")

        application._apply_speed()

        self.assertEqual(1.0, application._controller.speed)
        self.assertEqual("1.0", application._speed_var.get())

    def test_close_cancels_the_timer_and_destroys_the_window(self) -> None:
        application, root = _application(initial_path="/records/good")
        application._toggle_playback()
        job = application._playback_job

        root.protocol_handler()

        self.assertEqual([job], root.cancelled)
        self.assertIsNone(application._playback_job)
        self.assertFalse(application._controller.playing)
        self.assertTrue(root.destroyed)

    def test_close_without_a_record_is_safe(self) -> None:
        application, root = _application()

        root.protocol_handler()

        self.assertEqual([], root.cancelled)
        self.assertTrue(root.destroyed)


class ReplayNavigationTest(unittest.TestCase):
    def test_the_slider_jumps_to_a_frame_and_stops_playback(self) -> None:
        application, root = _application(initial_path="/records/good")
        application._toggle_playback()

        application._seek("1.8")

        self.assertEqual(2, application._controller.index)
        self.assertFalse(application._controller.playing)
        self.assertEqual(["job-1"], root.cancelled)

    def test_the_slider_never_leaves_the_record(self) -> None:
        application, _root = _application(initial_path="/records/good")
        for value, expected in (("99", 3), ("-4", 0)):
            with self.subTest(value=value):
                application._seek(value)
                self.assertEqual(expected, application._controller.index)

    def test_the_slider_following_the_playback_does_not_stop_it(self) -> None:
        """表示更新でsliderが動いた通知を、手動の移動と取り違えないこと。"""
        application, _root = _application(initial_path="/records/good")
        application._toggle_playback()

        application._seek("0.0")

        self.assertTrue(application._controller.playing)

    def test_the_slider_is_inert_without_a_record(self) -> None:
        application, _root = _application()
        application._seek("1")
        self.assertIsNone(application._controller)

    def test_keys_navigate_like_the_buttons(self) -> None:
        application, root = _application(initial_path="/records/good")
        seen = []
        for key in ("<Right>", "<Right>", "<Left>", "<Next>", "<Prior>", "<Home>"):
            root.press(key)
            seen.append(application._controller.index)

        self.assertEqual([1, 2, 1], seen[:3])
        self.assertEqual(0, seen[-1])
        root.press("<space>")
        self.assertTrue(application._controller.playing)


class ReplayViewpointTest(unittest.TestCase):
    def test_a_fixed_seat_stays_in_front_for_every_frame(self) -> None:
        application, root = _application(initial_path="/records/good")
        application._view_var.set("P3")
        application._apply_viewpoint()

        for _ in range(4):
            board = application._board_renderer.board
            self.assertEqual(
                "P3", next(s.name for s in board.seats if s.position == "bottom")
            )
            root.press("<Right>")

    def test_a_fixed_seat_never_moves_the_hand_to_another_seat(self) -> None:
        application, _root = _application(initial_path="/records/good")
        recorded = application._controller.position().frame.board
        owner = next(s.name for s in recorded.seats if s.position == "bottom")

        for viewpoint in VIEWPOINTS[1:]:
            with self.subTest(viewpoint=viewpoint):
                application._view_var.set(viewpoint)
                application._apply_viewpoint()
                shown = application._board_renderer.board
                self.assertEqual(recorded.hand_tiles, shown.hand_tiles)
                self.assertEqual(
                    owner,
                    next(
                        s.name for s in shown.seats if s.position == shown.hand_position
                    ),
                )

    def test_the_v_key_cycles_through_every_viewpoint(self) -> None:
        application, root = _application(initial_path="/records/good")
        seen = []
        for _ in VIEWPOINTS:
            root.press("<Key-v>")
            seen.append(application._view_var.get())

        self.assertEqual([*VIEWPOINTS[1:], VIEWPOINTS[0]], seen)

    def test_a_replayed_board_offers_nothing_to_click(self) -> None:
        application, _root = _application(initial_path="/records/good")
        self.assertEqual((), application._board_renderer.actions)
        self.assertEqual((), tuple(application._board_renderer._hits))


class ReplayDoesNotRunEngineOrPolicyTest(unittest.TestCase):
    def test_opening_and_navigating_never_starts_a_session_or_policy(self) -> None:
        with (
            patch("lisjong_play.session._run_session") as run_session,
            patch("lisjong_play.gui_bridge.run_gui_worker") as worker,
        ):
            application, root = _application(initial_path="/records/good")
            application._toggle_playback()
            root.scheduled[-1][1]()
            application._to_next_round()
            application._to_previous_round()
            application._to_first()

        run_session.assert_not_called()
        worker.assert_not_called()

    def test_replay_gui_does_not_import_the_live_session_worker(self) -> None:
        import lisjong_play.replay_controller as controller
        import lisjong_play.replay_gui as replay_gui
        import lisjong_play.replay_source as source

        for module in (replay_gui, controller, source):
            with self.subTest(module=module.__name__):
                self.assertFalse(hasattr(module, "run_gui_worker"))
                self.assertFalse(hasattr(module, "_run_session"))
                self.assertFalse(hasattr(module, "execute_policy"))

    def test_replay_source_and_controller_do_not_touch_tk(self) -> None:
        import lisjong_play.replay_controller as controller
        import lisjong_play.replay_source as source

        for module in (source, controller):
            with self.subTest(module=module.__name__):
                text = Path(module.__file__).read_text(encoding="utf-8")
                self.assertNotIn("import tkinter", text)
                self.assertNotIn("tkinter", text)


if __name__ == "__main__":
    unittest.main()
