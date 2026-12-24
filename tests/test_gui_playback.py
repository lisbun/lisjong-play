"""AIの打牌を1手ずつ見せる順番・間と、自動で答える条件を固定する。"""

import unittest

from lisjong_play.gui_model import GuiMeldView
from lisjong_play.gui_playback import (
    DEFAULT_SPEED,
    PLAYBACK_SPEEDS,
    AutomationSettings,
    TablePlayback,
    automatic_choice,
    forced_pass,
)
from lisjong_play.gui_progress import GuiProgress
from lisjong_play.gui_result import GuiRoundResultView, GuiWinView
from lisjong_play.table_scene import Announcement
from tests._board_fixtures import action, board, pass_action, pon, river_tile

DISCARD = GuiProgress("discard", "P2", tile="9s")


def result(*wins: tuple[str, str]) -> GuiRoundResultView:
    views = tuple(
        GuiWinView(name, name, method, None, (), None, (), (), "", "", "")
        for name, method in wins
    )
    return GuiRoundResultView("東1局", "", "", views, (), (), (), True)


class AutomaticChoiceTest(unittest.TestCase):
    calls = (action(0, title="ポン"), action(1, title="チー"), pass_action(2))

    def test_only_a_lone_pass_is_forced(self) -> None:
        self.assertEqual(7, forced_pass((pass_action(7),)))
        self.assertIsNone(forced_pass(self.calls))
        self.assertIsNone(forced_pass((action(3),)))

    def test_calls_are_declined_only_on_request(self) -> None:
        self.assertIsNone(automatic_choice(self.calls, AutomationSettings()))
        self.assertEqual(
            2, automatic_choice(self.calls, AutomationSettings(decline_calls=True))
        )

    def test_a_win_is_never_declined_automatically(self) -> None:
        settings = AutomationSettings(decline_calls=True, discard_drawn=True)
        ron = action(0, title="ロン", kind="win")
        self.assertIsNone(automatic_choice((ron, pass_action(1)), settings))
        self.assertIsNone(automatic_choice((ron, *self.calls[1:]), settings))

    def test_own_kan_choices_are_not_treated_as_a_declinable_call(self) -> None:
        turn = (
            action(0, title="暗槓"),
            action(1, style="tsumogiri", kind="discard", tile="1m"),
        )
        settings = AutomationSettings(decline_calls=True)
        self.assertIsNone(automatic_choice(turn, settings))

    def test_the_drawn_tile_is_discarded_only_when_nothing_else_is_legal(self) -> None:
        only = action(5, style="tsumogiri", kind="discard", tile="1m")
        self.assertEqual(5, automatic_choice((only,), AutomationSettings()))
        self.assertIsNone(
            automatic_choice((only,), AutomationSettings(discard_drawn=False))
        )
        tsumo = action(6, title="ツモ", kind="win")
        self.assertIsNone(automatic_choice((only, tsumo), AutomationSettings()))
        lone_hand_tile = action(5, style="discard", kind="discard", tile="1m")
        self.assertIsNone(automatic_choice((lone_hand_tile,), AutomationSettings()))


class TablePlaybackTest(unittest.TestCase):
    def test_a_discard_is_shown_before_the_next_snapshot(self) -> None:
        playback = TablePlayback()
        playback.snapshot(board(), own_decision=True)

        step = playback.progress(DISCARD)

        assert step.board is not None
        right = next(seat for seat in step.board.seats if seat.name == "P2")
        self.assertEqual("9s", right.river[-1].tile)
        self.assertEqual("right", step.board.active_position)
        self.assertGreater(step.hold, 0)

    def test_the_snapshot_always_replaces_the_interim_board(self) -> None:
        playback = TablePlayback()
        playback.snapshot(board(), own_decision=True)
        playback.progress(DISCARD)
        actual = board({"right": {"river": (river_tile("8s", latest=True),)}})

        step = playback.snapshot(actual, own_decision=True)

        self.assertEqual(actual, step.board)

    def test_a_forced_pass_keeps_the_marker_on_the_seat_that_moved(self) -> None:
        playback = TablePlayback()
        playback.snapshot(board(), own_decision=True)
        playback.progress(DISCARD)

        step = playback.snapshot(board(), own_decision=False)

        assert step.board is not None
        self.assertEqual("right", step.board.active_position)

    def test_a_round_opens_before_its_first_discards(self) -> None:
        playback = TablePlayback()
        actual = board({"right": {"river": (river_tile("9s", latest=True),)}})

        opening = playback.open_round(actual, (DISCARD,))
        shown = playback.progress(DISCARD).board

        assert opening is not None and opening.board is not None
        self.assertEqual([()] * 4, [seat.river for seat in opening.board.seats])
        self.assertGreater(opening.hold, 0)
        assert shown is not None
        self.assertEqual(actual.seats, shown.seats)

    def test_a_round_that_cannot_be_opened_changes_nothing(self) -> None:
        playback = TablePlayback()
        self.assertIsNone(playback.open_round(board(), (DISCARD,)))
        self.assertIsNone(playback.board)

    def test_the_added_tile_stays_known_on_later_snapshots(self) -> None:
        playback = TablePlayback()
        red_pon = GuiMeldView("ポン", ("5m", "5m", "5mr"), "P1", "5m")
        kakan = GuiMeldView("加槓", ("5m", "5m", "5m", "5mr"), "P1", "5m")
        playback.snapshot(
            board({"bottom": {"river": (river_tile("5m", latest=True),)}}),
            own_decision=False,
        )
        playback.progress(GuiProgress("call", "P2", meld=red_pon))
        actual = board({"right": {"melds": (kakan,)}})

        for step in (
            playback.progress(GuiProgress("kan_confirmed", "P2", meld=kakan)),
            playback.snapshot(actual, own_decision=False),
            playback.snapshot(actual, own_decision=True),
        ):
            assert step.board is not None
            right = next(seat for seat in step.board.seats if seat.name == "P2")
            self.assertEqual(["5m"], [meld.added_tile for meld in right.melds])

    def test_events_before_the_first_snapshot_wait_for_it(self) -> None:
        """最初の盤面から卓を戻せないときも、見出しと間を失わない。"""
        playback = TablePlayback()
        riichi = GuiProgress("riichi_declared", "P3", tile="9s", announcement="リーチ")

        first = playback.progress(riichi)
        step = playback.snapshot(
            board({"top": {"river": (river_tile("9s", latest=True),)}}),
            own_decision=False,
        )

        self.assertIsNone(first.board)
        self.assertEqual(0.0, first.hold)
        self.assertEqual((Announcement("top", "リーチ"),), step.announcements)
        self.assertGreater(step.hold, 0)
        assert step.board is not None
        self.assertEqual("top", step.board.active_position)

    def test_progress_that_does_not_fit_the_board_waits_for_the_snapshot(self) -> None:
        playback = TablePlayback()
        shown = playback.snapshot(board(), own_decision=True).board
        wrong = GuiProgress("call", "P3", meld=pon("9s", "P2"), announcement="ポン")

        step = playback.progress(wrong)
        later = playback.progress(DISCARD)

        self.assertEqual(shown, step.board)
        self.assertEqual(shown, later.board)
        after = playback.snapshot(board(), own_decision=True)
        self.assertEqual((Announcement("top", "ポン"),), after.announcements)

    def test_own_moves_are_held_shorter_than_the_others(self) -> None:
        def hold(name: str) -> float:
            playback = TablePlayback()
            playback.snapshot(board(), own_decision=True)
            return playback.progress(GuiProgress("discard", name, tile="1m")).hold

        self.assertLess(hold("P1"), hold("P2"))

    def test_every_winner_is_announced_at_their_own_seat(self) -> None:
        playback = TablePlayback()
        playback.snapshot(board(), own_decision=True)

        step = playback.round_end(result(("P2", "ロン"), ("P4", "ロン")))

        self.assertEqual(
            (Announcement("right", "ロン"), Announcement("left", "ロン")),
            step.announcements,
        )

    def test_a_finished_round_never_leaks_into_the_next_one(self) -> None:
        playback = TablePlayback()
        playback.snapshot(board(), own_decision=True)
        playback.reset()

        self.assertIsNone(playback.progress(DISCARD).board)

    def test_speed_choices_are_ordered_and_include_the_default(self) -> None:
        seconds = [value for _, value in PLAYBACK_SPEEDS]
        self.assertEqual(sorted(seconds), seconds)
        self.assertEqual(0.0, seconds[0])
        self.assertIn(DEFAULT_SPEED, dict(PLAYBACK_SPEEDS))


if __name__ == "__main__":
    unittest.main()
