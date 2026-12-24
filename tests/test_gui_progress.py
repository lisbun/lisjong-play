"""順序付きprogressを1件ずつ反映した途中経過が、次の正規盤面と一致することを固定する。"""

import random
import unittest
from dataclasses import replace

from lisjong_engine.action_descriptor import ActionDescriptor
from lisjong_engine.observation import SeatObservation
from lisjong_engine.round_completion import RoundCompletionFact
from lisjong_engine.round_progress import RoundProgressFact

from lisjong_play.gui_model import (
    GuiBoardView,
    GuiMeldView,
    GuiRiverTile,
    GuiSeatView,
    build_gui_action_views,
    build_gui_board_view,
)
from lisjong_play.gui_progress import (
    GuiProgress,
    GuiProgressError,
    apply_gui_progress,
    build_gui_progress,
    tile_label_key,
)
from lisjong_play.renderer import UnsupportedDeliveryItemError
from lisjong_play.session import _run_session


def board(**changes: object) -> GuiBoardView:
    seats = tuple(
        GuiSeatView(position, name, 25_000, "", (), (), name=name)
        for position, name in (
            ("bottom", "P1"),
            ("right", "P2"),
            ("top", "P3"),
            ("left", "P4"),
        )
    )
    base = GuiBoardView(
        "東1局 0本場", "自摸番", "", ("1m",), seats, ("1m", "5m", "5mr"), "東"
    )
    return replace(base, **changes)


def seat_of(value: GuiBoardView, name: str) -> GuiSeatView:
    return next(seat for seat in value.seats if seat.name == name)


class ProgressReductionTest(unittest.TestCase):
    def test_own_discard_leaves_the_hand_and_takes_in_the_drawn_tile(self) -> None:
        result = apply_gui_progress(board(), GuiProgress("discard", "P1", tile="1m"))

        self.assertEqual(("5m", "5mr", "東"), result.hand_tiles)
        self.assertIsNone(result.drawn_tile)
        self.assertEqual(
            (GuiRiverTile("1m", False, False, None, True),),
            seat_of(result, "P1").river,
        )

    def test_other_discard_never_touches_the_own_hand(self) -> None:
        before = board()
        result = apply_gui_progress(
            before, GuiProgress("discard", "P3", tile="9s", is_tsumogiri=True)
        )

        self.assertEqual(before.hand_tiles, result.hand_tiles)
        self.assertEqual(before.drawn_tile, result.drawn_tile)
        self.assertTrue(seat_of(result, "P3").river[-1].is_tsumogiri)

    def test_only_the_newest_discard_is_marked_latest(self) -> None:
        result = board()
        for seat in ("P2", "P3"):
            result = apply_gui_progress(result, GuiProgress("discard", seat, tile="9s"))

        self.assertFalse(seat_of(result, "P2").river[-1].is_latest)
        self.assertTrue(seat_of(result, "P3").river[-1].is_latest)

    def test_riichi_marks_the_declared_tile_and_then_the_seat(self) -> None:
        shown = board()
        steps = (
            (GuiProgress("discard", "P2", tile="9s"), "", False),
            (GuiProgress("riichi_declared", "P2", tile="9s"), "宣言中", True),
            (GuiProgress("riichi_established", "P2"), "立直", True),
        )
        for progress, label, declared in steps:
            shown = apply_gui_progress(shown, progress)
            with self.subTest(kind=progress.kind):
                seat = seat_of(shown, "P2")
                self.assertEqual(label, seat.riichi)
                self.assertEqual(declared, seat.river[-1].is_riichi_declaration)

        failed = apply_gui_progress(shown, GuiProgress("riichi_failed", "P2"))
        self.assertEqual("", seat_of(failed, "P2").riichi)

    def test_unknown_or_inconsistent_progress_is_rejected(self) -> None:
        meld = GuiMeldView("ポン", ("9s", "9s", "9s"), "P2", "9s")
        cases = (
            GuiProgress("discard", "P9", tile="1m"),
            GuiProgress("discard", "P1", tile="9p"),
            GuiProgress("call", "P3", meld=meld),
            GuiProgress("riichi_declared", "P2", tile="1m"),
            GuiProgress("kan_confirmed", "P2", meld=replace(meld, type_label="加槓")),
        )
        for progress in cases:
            with self.subTest(progress=progress), self.assertRaises(GuiProgressError):
                apply_gui_progress(board(), progress)

    def test_unknown_fact_type_is_rejected(self) -> None:
        with self.assertRaises(UnsupportedDeliveryItemError):
            build_gui_progress(object())  # type: ignore[arg-type]

    def test_labels_sort_like_the_authoritative_hand(self) -> None:
        labels = ["中", "5mr", "東", "1p", "5m", "9s", "白", "2m"]
        self.assertEqual(
            ["2m", "5m", "5mr", "1p", "9s", "東", "白", "中"],
            sorted(labels, key=tile_label_key),
        )


class WholeMatchReductionTest(unittest.TestCase):
    """実際の半荘で、途中経過と正規盤面の公開情報・自分の手牌を突き合わせる。"""

    def check_match(self, seed: int) -> set[str]:
        rng = random.Random(seed)
        shown: GuiBoardView | None = None
        kinds: set[str] = set()

        def select(
            observation: SeatObservation, options: tuple[ActionDescriptor, ...]
        ) -> ActionDescriptor:
            nonlocal shown
            actual = build_gui_board_view(observation)
            if shown is not None:
                self.assertEqual(actual.dora_indicators, shown.dora_indicators)
                self.assertEqual(actual.hand_tiles, shown.hand_tiles)
                for expected, seat in zip(actual.seats, shown.seats, strict=True):
                    self.assertEqual(expected.river, seat.river)
                    self.assertEqual(expected.melds, seat.melds)
                    self.assertEqual(expected.riichi, seat.riichi)
            shown = actual
            views = build_gui_action_views(options)
            eager = [v.option_index for v in views if v.kind in ("call", "riichi")]
            if eager and rng.random() < 0.8:
                return options[rng.choice(eager)]
            return options[rng.randrange(len(options))]

        def deliver(batch: tuple[object, ...]) -> None:
            nonlocal shown
            for item in batch:
                if isinstance(item, RoundCompletionFact):
                    shown = None
                elif isinstance(item, RoundProgressFact):
                    progress = build_gui_progress(item)
                    kinds.add(progress.kind)
                    if shown is not None:
                        shown = apply_gui_progress(shown, progress)

        _run_session(
            seed=seed,
            opponent="minimal",
            human_selector=select,
            on_delivery=deliver,
            on_round_evidence_complete=None,
        )
        return kinds

    def test_every_snapshot_equals_the_reduced_progress(self) -> None:
        kinds = self.check_match(4)

        self.assertLessEqual({"discard", "call", "kan_confirmed", "dora"}, kinds)


if __name__ == "__main__":
    unittest.main()
