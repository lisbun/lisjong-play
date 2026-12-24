import unittest
from dataclasses import replace

from lisjong_engine.action_descriptor import (
    AnkanActionDescriptor,
    ChiActionDescriptor,
    DaiminkanActionDescriptor,
    DiscardActionDescriptor,
    PassActionDescriptor,
    PonActionDescriptor,
    RiichiActionDescriptor,
)
from lisjong_engine.observation import ObservationDecisionKind
from lisjong_engine.public_state import (
    PublicDiscard,
    PublicMeld,
    PublicMeldType,
    PublicRiichiStatus,
    SeatDiscards,
    SeatMelds,
)
from lisjong_engine.seat import Seat
from lisjong_engine.tile import TileCategory

from lisjong_play.gui_model import (
    GuiMeldView,
    GuiProjectionError,
    GuiRiverTile,
    build_gui_action_views,
    build_gui_board_view,
    orient_board,
)
from tests._fixtures import observation, tile


class GuiBoardViewTest(unittest.TestCase):
    def test_projects_viewer_relative_table_from_seat_observation(self) -> None:
        discards = tuple(
            SeatDiscards(
                seat,
                (
                    PublicDiscard(
                        tile=tile(rank=index),
                        is_tsumogiri=seat is Seat.SOUTH,
                        order=4 - index,
                        is_riichi_declaration=seat is Seat.WEST,
                        called_by=Seat.NORTH if seat is Seat.EAST else None,
                    ),
                ),
            )
            for index, seat in enumerate(Seat, start=1)
        )
        value = build_gui_board_view(
            observation(
                viewer_seat=Seat.SOUTH,
                dealer_seat=Seat.WEST,
                self_riichi=PublicRiichiStatus.ESTABLISHED,
                drawn=tile(TileCategory.PINZU, 5, red=True),
                hand_tiles=(
                    tile(TileCategory.SOUZU, 9),
                    tile(TileCategory.MANZU, 1),
                    tile(TileCategory.PINZU, 5, red=True),
                ),
                discards=discards,
            )
        )

        seats = {seat.position: seat for seat in value.seats}
        self.assertEqual("P2（北家）", seats["bottom"].label)
        self.assertEqual("P3（東家）", seats["right"].label)
        self.assertEqual("P4（南家）", seats["top"].label)
        self.assertEqual("P1（西家）", seats["left"].label)
        self.assertEqual(25_000, seats["bottom"].score)
        self.assertEqual("立直", seats["bottom"].riichi)
        self.assertEqual(
            (GuiRiverTile("1m", False, False, "P4", True),), seats["left"].river
        )
        self.assertEqual(
            (GuiRiverTile("2m", True, False, None),), seats["bottom"].river
        )
        self.assertEqual((GuiRiverTile("3m", False, True, None),), seats["right"].river)
        self.assertEqual("東1局 0本場", value.round_label)
        self.assertEqual("自摸番", value.decision_label)
        self.assertEqual(("3p",), value.dora_indicators)
        self.assertEqual(("1m", "9s"), value.hand_tiles)
        self.assertEqual("5pr", value.drawn_tile)

    def test_structured_facts_repeat_the_same_observation(self) -> None:
        """中央の部品表示用の値が、1行表示と同じobservationから来ること。"""
        source = observation(viewer_seat=Seat.SOUTH, dealer_seat=Seat.WEST)
        value = build_gui_board_view(source)

        self.assertEqual("東1局", value.round_name)
        self.assertEqual(
            (source.honba, source.riichi_sticks, source.remaining_live_wall_count),
            (value.honba, value.riichi_sticks, value.live_wall_remaining),
        )
        self.assertEqual(
            ("bottom", "bottom"), (value.hand_position, value.active_position)
        )
        self.assertEqual(("3p",), value.dora_indicators)
        self.assertEqual(("4p",), value.dora_tiles)
        self.assertEqual(
            {"P1": "西", "P2": "北", "P3": "東", "P4": "南"},
            {seat.name: seat.wind for seat in value.seats},
        )
        self.assertEqual(["P3"], [seat.name for seat in value.seats if seat.is_dealer])

    def test_no_discard_is_marked_latest_before_the_first_one(self) -> None:
        value = build_gui_board_view(observation())
        self.assertFalse(any(cell.is_latest for s in value.seats for cell in s.river))

    def test_projects_public_meld_without_hidden_state(self) -> None:
        base = observation()
        one = tile(rank=1)
        pon = PublicMeld(
            PublicMeldType.PON,
            (one, one, one),
            Seat.SOUTH,
            one,
        )
        with_meld = replace(
            base,
            melds=tuple(
                SeatMelds(seat, (pon,) if seat is Seat.EAST else ()) for seat in Seat
            ),
        )

        value = build_gui_board_view(with_meld)

        bottom = next(seat for seat in value.seats if seat.position == "bottom")
        self.assertEqual(
            (GuiMeldView("ポン", ("1m", "1m", "1m"), "P2", "1m"),), bottom.melds
        )

    def test_projects_concealed_meld_without_from_seat_or_called_tile(self) -> None:
        base = observation()
        one = tile(rank=1)
        ankan = PublicMeld(PublicMeldType.ANKAN, (one, one, one, one), None, None)
        with_meld = replace(
            base,
            melds=tuple(
                SeatMelds(seat, (ankan,) if seat is Seat.EAST else ()) for seat in Seat
            ),
        )

        value = build_gui_board_view(with_meld)

        bottom = next(seat for seat in value.seats if seat.position == "bottom")
        self.assertEqual(
            (GuiMeldView("暗槓", ("1m", "1m", "1m", "1m"), None, None),), bottom.melds
        )

    def test_reaction_does_not_invent_a_drawn_tile(self) -> None:
        value = build_gui_board_view(
            observation(decision_kind=ObservationDecisionKind.DISCARD_REACTION)
        )
        self.assertIsNone(value.drawn_tile)


class OrientBoardTest(unittest.TestCase):
    def test_only_the_seating_turns(self) -> None:
        value = build_gui_board_view(observation(viewer_seat=Seat.SOUTH))
        turned = orient_board(value, "P4")

        self.assertEqual(
            {"P4": "bottom", "P1": "right", "P2": "top", "P3": "left"},
            {seat.name: seat.position for seat in turned.seats},
        )
        # 手牌は判断中の席(P2)に残り、手前の席のものとしては扱わない。
        self.assertEqual(("top", "top"), (turned.hand_position, turned.active_position))
        self.assertEqual(value, orient_board(turned, "P2"))

    def test_an_unknown_seat_fails_closed(self) -> None:
        with self.assertRaises(GuiProjectionError):
            orient_board(build_gui_board_view(observation()), "P5")


class GuiActionViewTest(unittest.TestCase):
    def test_buttons_carry_the_melded_tiles_in_hand_order(self) -> None:
        def view(option: object) -> tuple[str, str, tuple[str, ...], str | None]:
            (value,) = build_gui_action_views((option,))  # type: ignore[arg-type]
            return (value.kind, value.title, value.tiles, value.called_tile)

        four, red, six = tile(rank=4), tile(rank=5, red=True), tile(rank=6)
        for option, expected in (
            (
                ChiActionDescriptor(red, (four, six), Seat.NORTH),
                ("call", "チー", ("4m", "5mr", "6m"), "5mr"),
            ),
            (
                PonActionDescriptor(four, (four, four), Seat.WEST),
                ("call", "ポン", ("4m",) * 3, "4m"),
            ),
            (
                DaiminkanActionDescriptor(four, (four,) * 3, Seat.WEST),
                ("call", "大明槓", ("4m",) * 4, "4m"),
            ),
            (AnkanActionDescriptor((six,) * 4), ("call", "暗槓", ("6m",) * 4, None)),
            (RiichiActionDescriptor(), ("riichi", "立直", (), None)),
            (PassActionDescriptor(four, Seat.WEST), ("pass", "パス", (), None)),
        ):
            with self.subTest(option=type(option).__name__):
                self.assertEqual(expected, view(option))

    def test_preserves_option_indices_and_distinguishes_shortcuts(self) -> None:
        one = tile(rank=1)
        red = tile(TileCategory.MANZU, 5, red=True)
        actions = (
            RiichiActionDescriptor(),
            DiscardActionDescriptor(one, False),
            DiscardActionDescriptor(red, True),
            PassActionDescriptor(one, Seat.SOUTH),
        )

        views = build_gui_action_views(actions)

        self.assertEqual((0, 1, 2, 3), tuple(value.option_index for value in views))
        self.assertEqual(
            ("action", "discard", "tsumogiri", "pass"),
            tuple(value.style for value in views),
        )
        self.assertEqual((None, "1m", "5mr", None), tuple(v.tile_label for v in views))

    def test_unknown_action_fails_closed(self) -> None:
        with self.assertRaises(TypeError):
            build_gui_action_views((object(),))  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
