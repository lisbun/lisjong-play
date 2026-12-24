"""結果画面の表示modelが、engineの確定値だけを並べることを固定する。"""

import unittest
from dataclasses import replace

from lisjong_engine.match_state import MatchEndReason
from lisjong_engine.public_state import SeatPointDelta, SeatScore
from lisjong_engine.round_completion import (
    MatchCompletionFact,
    RoundCompletionDoraCount,
    RoundCompletionDoraIndicators,
    SeatFinalResult,
)
from lisjong_engine.round_result import AbortiveDrawReason
from lisjong_engine.score import ScoreLimit
from lisjong_engine.seat import Seat
from lisjong_engine.tile import TileCategory
from lisjong_engine.win_context import WinMethod

from lisjong_play.gui_result import (
    _ABORTIVE_LABELS,
    _END_REASON_LABELS,
    build_gui_match_result,
    build_gui_round_result,
)
from tests._fixtures import tile
from tests.test_renderer import round_fact
from tests.test_round_score_renderer import _normal_candidate, _win_fact, _winner


class RoundResultTest(unittest.TestCase):
    def test_a_ron_lists_the_hand_yaku_dora_and_payment(self) -> None:
        candidate = _normal_candidate(
            dora_count=RoundCompletionDoraCount(
                visible=2, ura=1, red=1, kan=0, kan_ura=0
            ),
            total_han=6,
            score_limit=ScoreLimit.HANEMAN,
            ron_payment=12_000,
        )
        view = build_gui_round_result(
            _win_fact(
                winners=(_winner(candidates=(candidate,), with_meld=True),),
                indicators=RoundCompletionDoraIndicators(
                    visible=(tile(TileCategory.PINZU, 4),),
                    kan=(tile(TileCategory.SOUZU, 8),),
                    ura=(tile(TileCategory.PINZU, 2),),
                    kan_ura=(),
                ),
            )
        )

        (win,) = view.wins
        self.assertEqual(("ロン", "P2 が放銃"), (view.headline, view.detail))
        self.assertEqual(("P1", "P1（東家）", "P2"), (win.name, win.label, win.source))
        self.assertEqual((("2p", "3p", "4p"), "5p"), (win.hand_tiles, win.winning_tile))
        self.assertEqual(("9s",) * 4, win.melds[0].tiles)
        self.assertEqual(
            (("立直", "1翻"), ("平和", "1翻"), ("ドラ", "2翻"), ("赤ドラ", "1翻"))
            + (("裏ドラ", "1翻"),),
            win.yaku,
        )
        self.assertEqual(
            ("6翻 30符", "跳満", "12,000点"), (win.value, win.limit, win.points)
        )
        self.assertEqual(
            (("4p", "8s"), ("2p",)), (view.dora_indicators, view.ura_indicators)
        )

    def test_tsumo_payments_name_who_pays(self) -> None:
        def points(dealer: int | None, other: int) -> str:
            candidate = _normal_candidate(
                ron_payment=None,
                tsumo_dealer_payment=dealer,
                tsumo_non_dealer_payment=other,
            )
            winner = _winner(win_method=WinMethod.TSUMO, candidates=(candidate,))
            view = build_gui_round_result(
                _win_fact(winners=(winner,), source_seat=None)
            )
            self.assertEqual("", view.detail)
            return view.wins[0].points

        self.assertEqual("親 2,000 / 子 1,000点", points(2_000, 1_000))
        self.assertEqual("2,000点オール", points(None, 2_000))

    def test_equal_interpretations_are_counted_not_merged(self) -> None:
        winner = _winner(candidates=(_normal_candidate(), _normal_candidate()))
        view = build_gui_round_result(_win_fact(winners=(winner,)))
        self.assertEqual(1, view.wins[0].other_interpretations)

    def test_scores_before_the_settlement_come_from_the_engine_delta(self) -> None:
        fact = replace(
            _win_fact(winners=(_winner(),)),
            point_deltas=tuple(
                SeatPointDelta(seat, delta)
                for seat, delta in zip(Seat, (2_000, -2_000, 0, 0), strict=True)
            ),
            scores_after=tuple(
                SeatScore(seat, score)
                for seat, score in zip(
                    Seat, (27_000, 23_000, 25_000, 25_000), strict=True
                )
            ),
        )
        lines = build_gui_round_result(fact).scores
        self.assertEqual(
            [
                ("P1", 25_000, 2_000, 27_000, "ロン"),
                ("P2", 25_000, -2_000, 23_000, "放銃"),
            ],
            [(v.name, v.before, v.delta, v.after, v.note) for v in lines[:2]],
        )

    def test_an_exhaustive_draw_names_the_tenpai_seats(self) -> None:
        view = build_gui_round_result(round_fact(has_next_round=False))
        self.assertEqual(("流局", "聴牌: P1"), (view.headline, view.detail))
        self.assertEqual("聴牌", view.scores[0].note)
        self.assertEqual((), view.wins)
        self.assertFalse(view.has_next_round)

        nobody = replace(round_fact(has_next_round=True), tenpai_seats=())
        self.assertEqual("全員ノーテン", build_gui_round_result(nobody).detail)

    def test_every_abortive_reason_has_a_japanese_name(self) -> None:
        self.assertEqual({v.value for v in AbortiveDrawReason}, set(_ABORTIVE_LABELS))

    def test_other_inputs_are_rejected(self) -> None:
        with self.assertRaises(TypeError):
            build_gui_round_result(object())  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            build_gui_match_result(object())  # type: ignore[arg-type]


class MatchResultTest(unittest.TestCase):
    def test_ranks_are_ordered_and_points_keep_one_decimal(self) -> None:
        view = build_gui_match_result(
            MatchCompletionFact(
                end_reason=MatchEndReason.FINAL_ROUND,
                final_scores=tuple(
                    SeatScore(seat, score)
                    for seat, score in zip(
                        Seat, (19_600, 21_600, 25_600, 33_200), strict=True
                    )
                ),
                final_results=tuple(
                    SeatFinalResult(seat=seat, rank=rank, final_points=points)
                    for seat, rank, points in zip(
                        Seat, (4, 3, 2, 1), (-404, -184, 56, 532), strict=True
                    )
                ),
            )
        )
        self.assertEqual(
            [(1, "P4", 33_200, "+53.2"), (2, "P3", 25_600, "+5.6")],
            [(v.rank, v.name, v.points, v.final_points) for v in view.ranks[:2]],
        )
        self.assertEqual("-40.4", view.ranks[3].final_points)
        self.assertEqual("最終局終了", view.reason)

    def test_every_end_reason_has_a_japanese_name(self) -> None:
        self.assertEqual({v.value for v in MatchEndReason}, set(_END_REASON_LABELS))


if __name__ == "__main__":
    unittest.main()
