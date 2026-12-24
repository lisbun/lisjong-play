"""卓のlayoutを、displayなしで座標として検証する。"""

import unittest
from collections.abc import Iterable, Sequence
from dataclasses import replace
from itertools import combinations

from lisjong_play.gui_model import (
    TABLE_POSITIONS,
    GuiActionView,
    GuiBoardView,
    GuiMeldView,
)
from lisjong_play.table_scene import (
    Announcement,
    Scene,
    SceneError,
    SceneOptions,
    ScenePanel,
    SceneRing,
    SceneStanding,
    SceneText,
    SceneTile,
    action_keys,
    build_table_scene,
    choice_order,
    hand_choices,
    item_bounds,
)
from tests._board_fixtures import (
    action,
    board,
    discard_actions,
    pass_action,
    pon,
    river_tile,
)

SIZES = ((900, 560), (1040, 760), (1320, 820), (1900, 1000))
KAN = GuiMeldView("暗槓", ("5m", "5m", "5m", "5mr"), None, None)


def build(
    value: GuiBoardView,
    actions: Sequence[GuiActionView] = (),
    size: tuple[int, int] = (1040, 760),
    **options: object,
) -> Scene:
    return build_table_scene(
        value, actions, width=size[0], height=size[1], options=SceneOptions(**options)
    )


def group_box(scene: Scene, group: str) -> tuple[int, int, int, int] | None:
    """groupが占める範囲。`action:`のように`:`で終わる名前は前方一致で集める。"""
    boxes = [
        item_bounds(item)
        for item in scene.items
        if (item.group == group or (group[-1] == ":" and item.group.startswith(group)))
        and not isinstance(item, SceneText)
    ]
    if not boxes:
        return None
    return (
        min(box[0] for box in boxes),
        min(box[1] for box in boxes),
        max(box[2] for box in boxes),
        max(box[3] for box in boxes),
    )


def tiles(scene: Scene, group: str) -> list[SceneTile]:
    return [
        item
        for item in scene.items
        if isinstance(item, SceneTile) and item.group == group
    ]


def busy_board(river: int = 21, *, own_melds: int = 0, far_melds: int = 3):
    """終局近くの混み合った卓。"""
    seats = {}
    for index, position in enumerate(TABLE_POSITIONS):
        count = own_melds if position == "bottom" else far_melds
        source = f"P{(index + 1) % 4 + 1}"
        seats[position] = {
            "river": tuple(
                river_tile("9s", riichi=number == 5, latest=number == river - 1)
                for number in range(river)
            ),
            "melds": tuple(pon("東", source) for _ in range(count)),
            "riichi": "立直",
        }
    hand = ("1m",) * (13 - 3 * own_melds)
    return board(seats, hand_tiles=hand)


class SceneGeometryTest(unittest.TestCase):
    def assert_separated(self, scene: Scene, prefixes: Iterable[str]) -> None:
        # 牌の厚みと枠線の分だけは、隣へかかってよい。
        slack = max(3, scene.unit * 0.2)
        boxes = {name: group_box(scene, name) for name in prefixes}
        for (first, a), (second, b) in combinations(boxes.items(), 2):
            if a is None or b is None:
                continue
            across = min(a[2], b[2]) - max(a[0], b[0])
            down = min(a[3], b[3]) - max(a[1], b[1])
            self.assertFalse(
                across > slack and down > slack,
                f"{first}{a} overlaps {second}{b} in {scene.width}x{scene.height}",
            )

    def assert_inside(self, scene: Scene) -> None:
        for item in scene.items:
            left, top, right, bottom = item_bounds(item)
            self.assertTrue(
                left >= -2
                and top >= -2
                and right <= scene.width + 2
                and bottom <= scene.height + 2,
                f"{item} is outside {scene.width}x{scene.height}",
            )

    def test_a_crowded_table_stays_inside_and_separated(self) -> None:
        groups = ["center", "hand", "meld:bottom"]
        groups += [f"river:{position}" for position in TABLE_POSITIONS]
        groups += [f"{k}:{p}" for p in TABLE_POSITIONS[1:] for k in ("hand", "meld")]
        for size in SIZES:
            for own in (0, 2, 4):
                for far_melds in (0, 3):
                    value = busy_board(own_melds=own, far_melds=far_melds)
                    with self.subTest(size=size, own=own, far=far_melds):
                        scene = build(value, discard_actions(value), size)
                        self.assert_inside(scene)
                        self.assert_separated(scene, groups)

    def test_spectator_table_stays_inside_and_separated(self) -> None:
        for size in SIZES:
            for position in TABLE_POSITIONS:
                value = replace(
                    busy_board(own_melds=2, far_melds=2), hand_position=position
                )
                with self.subTest(size=size, hand=position):
                    scene = build(value, (), size, large_hand=False, prompt="P2 打牌")
                    self.assert_inside(scene)
                    self.assert_separated(
                        scene,
                        [f"river:{p}" for p in TABLE_POSITIONS]
                        + [f"hand:{p}" for p in TABLE_POSITIONS]
                        + [f"meld:{p}" for p in TABLE_POSITIONS]
                        + ["center", "prompt"],
                    )

    def test_a_very_long_river_never_reaches_a_neighbour(self) -> None:
        """全員が副露を繰り返した局の、通常より長い河。"""
        for size in SIZES:
            with self.subTest(size=size):
                scene = build(busy_board(river=30, far_melds=2), (), size)
                self.assert_inside(scene)
                self.assertEqual(30, len(tiles(scene, "river:left")))

    def test_buttons_do_not_cover_the_hand_or_the_side_seats(self) -> None:
        value = busy_board(own_melds=0, far_melds=3)
        options = [
            action(index, title="チー", tiles=("4m", "5m", "6m"), called="4m")
            for index in range(3)
        ]
        options += [
            action(3, title="ポン", tiles=("4m",) * 3, called="4m"),
            action(4, title="大明槓", tiles=("4m",) * 4, called="4m"),
            action(5, title="ロン", kind="win", tiles=("4m",)),
            pass_action(6),
        ]
        for size in SIZES:
            with self.subTest(size=size):
                scene = build(value, options, size)
                self.assert_inside(scene)
                self.assert_separated(
                    scene,
                    ["action:", "river:bottom", "hand:left", "hand:right"]
                    + ["meld:left", "meld:right"],
                )
                buttons = group_box(scene, "action:")
                hand = tiles(scene, "hand")
                assert buttons is not None
                self.assertLessEqual(buttons[3], min(item.y for item in hand) + 2)

    def test_the_left_melds_keep_clear_of_a_raised_hand_tile(self) -> None:
        for size in SIZES:
            with self.subTest(size=size):
                scene = build(busy_board(far_melds=3), (), size)
                melds = group_box(scene, "meld:left")
                hand = group_box(scene, "hand")
                assert melds is not None and hand is not None
                self.assertGreaterEqual(hand[1] - melds[3], scene.unit * 0.4)

    def test_four_own_kans_never_cover_the_hand(self) -> None:
        kakan = GuiMeldView("加槓", ("5m", "5m", "5m", "5mr"), "P3", "5m")
        for size in (*SIZES, (900, 860)):
            for meld in (KAN, kakan):
                with self.subTest(size=size, meld=meld.type_label):
                    value = board(
                        {"bottom": {"melds": (meld,) * 4}}, hand_tiles=("東",)
                    )
                    scene = build(value, discard_actions(value), size)
                    self.assert_inside(scene)
                    self.assert_separated(scene, ["hand", "meld:bottom"])

    def test_too_small_a_window_keeps_a_readable_minimum(self) -> None:
        self.assertGreaterEqual(build(board(), (), (300, 200)).unit, 14)

    def test_invalid_sizes_and_seat_sets_fail_closed(self) -> None:
        with self.assertRaises(SceneError):
            build(board(), (), (0, 100))
        value = board()
        with self.assertRaises(SceneError):
            build(replace(value, seats=(value.seats[0],) * 4))


class RiverTest(unittest.TestCase):
    def test_a_river_breaks_after_six_tiles_and_faces_its_owner(self) -> None:
        river = tuple(river_tile("1m") for _ in range(8))
        scene = build(
            board({position: {"river": river} for position in TABLE_POSITIONS})
        )

        for turns, position in enumerate(TABLE_POSITIONS):
            with self.subTest(position=position):
                shown = tiles(scene, f"river:{position}")
                self.assertEqual({turns}, {item.quarter_turns for item in shown})
                lines = {item.x if turns % 2 else item.y for item in shown}
                self.assertEqual(2, len(lines))

    def test_each_discard_fact_changes_only_its_own_tile(self) -> None:
        scene = build(
            board(
                {
                    "bottom": {
                        "river": (
                            river_tile("1m"),
                            river_tile("2m", tsumogiri=True),
                            river_tile("3m", riichi=True, tsumogiri=True),
                            river_tile("4m", tsumogiri=True, called_by="P3"),
                        )
                    }
                }
            )
        )

        shown = {item.label: item for item in tiles(scene, "river:bottom")}
        self.assertEqual(
            {"1m": "normal", "2m": "tsumogiri", "3m": "tsumogiri", "4m": "called"},
            {label: item.variant for label, item in shown.items()},
        )
        self.assertEqual(1, shown["3m"].quarter_turns)
        self.assertEqual(0, shown["1m"].quarter_turns)

    def test_only_a_latest_discard_that_still_lies_in_the_river_is_ringed(self) -> None:
        def rings(**facts: object) -> int:
            value = board({"top": {"river": (river_tile("1m", **facts),)}})
            return sum(isinstance(item, SceneRing) for item in build(value).items)

        self.assertEqual(1, rings(latest=True))
        self.assertEqual(0, rings())
        self.assertEqual(0, rings(latest=True, called_by="P1"))


class MeldTest(unittest.TestCase):
    def shown(self, meld: GuiMeldView) -> list[SceneTile]:
        return tiles(build(board({"bottom": {"melds": (meld,)}})), "meld:bottom")

    def test_the_sideways_tile_points_at_the_seat_it_came_from(self) -> None:
        """左端=上家(P4)、中央=対面(P3)、右端=下家(P2)。"""
        for source, slot in (("P4", 0), ("P3", 1), ("P2", 2)):
            with self.subTest(source=source):
                shown = sorted(self.shown(pon("東", source)), key=lambda item: item.x)
                sideways = [index for index, t in enumerate(shown) if t.quarter_turns]
                self.assertEqual([slot], sideways)

    def test_a_called_run_turns_the_called_tile(self) -> None:
        chi = GuiMeldView("チー", ("4m", "5m", "6m"), "P4", "5m")
        self.assertEqual(
            ["5m"], [item.label for item in self.shown(chi) if item.quarter_turns]
        )

    def test_a_concealed_kan_hides_its_ends_but_keeps_the_red_five_visible(
        self,
    ) -> None:
        shown = sorted(self.shown(KAN), key=lambda item: item.x)
        self.assertEqual([None, "5m", "5mr", None], [item.label for item in shown])

    def test_an_added_kan_stacks_on_the_sideways_tile(self) -> None:
        kakan = GuiMeldView("加槓", ("5m", "5m", "5m", "5mr"), "P2", "5m")
        sideways = [item for item in self.shown(kakan) if item.quarter_turns]
        self.assertEqual(2, len(sideways))
        self.assertEqual(1, len({item.x for item in sideways}))

    def test_the_tile_added_to_a_kan_lies_beyond_the_called_one(self) -> None:
        """加えた牌が分からなければ、赤牌は元のポンの側に置く。"""
        for added, expected in (("5mr", "5mr"), ("5m", "5m"), (None, "5m")):
            meld = GuiMeldView("加槓", ("5m", "5m", "5m", "5mr"), "P2", "5m", added)
            with self.subTest(added=added):
                shown = self.shown(meld)
                top = min(shown, key=lambda item: item.y)
                self.assertEqual((expected, 1), (top.label, top.quarter_turns))
                self.assertCountEqual(meld.tiles, [item.label for item in shown])

    def test_an_impossible_source_fails_closed(self) -> None:
        for source in ("P1", "P9"):
            with self.subTest(source=source), self.assertRaises(SceneError):
                self.shown(pon("東", source))


class HandTest(unittest.TestCase):
    def test_every_legal_discard_is_clickable_and_nothing_else(self) -> None:
        value = board()
        actions = discard_actions(value)
        scene = build(value, actions)

        self.assertEqual(
            {entry.option_index for entry in actions},
            {hit.option_index for hit in scene.hits},
        )
        self.assertEqual((), build(value).hits)

    def test_same_tiles_share_one_option_and_illegal_tiles_are_disabled(self) -> None:
        value = board(hand_tiles=("1m", "1m", "2m"), drawn_tile="1m")
        actions = (
            action(4, style="discard", kind="discard", title="打牌", tile="1m"),
            action(9, style="tsumogiri", kind="discard", title="ツモ切り", tile="1m"),
        )
        scene = build(value, actions)

        self.assertEqual(
            [4, 4, None, 9], [item.option_index for item in tiles(scene, "hand")]
        )
        self.assertEqual(
            ["normal", "normal", "disabled", "normal"],
            [item.variant for item in tiles(scene, "hand")],
        )

    def test_a_tsumogiri_never_stands_in_for_a_hand_discard(self) -> None:
        value = board(hand_tiles=("7p",), drawn_tile="8p")
        wrong = action(
            0, style="tsumogiri", kind="discard", title="ツモ切り", tile="7p"
        )
        self.assertEqual((None, None), hand_choices(value, (wrong,)))

    def test_the_selected_tile_is_raised(self) -> None:
        value = board(hand_tiles=("1m", "2m"), drawn_tile=None)
        scene = build(value, discard_actions(value), selected_option=1)
        first, second = tiles(scene, "hand")
        self.assertLess(second.y, first.y)

    def test_the_drawn_tile_is_set_apart(self) -> None:
        shown = tiles(build(board()), "hand")
        gaps = [b.x - a.x for a, b in zip(shown, shown[1:], strict=False)]
        self.assertGreater(gaps[-1], max(gaps[:-1]))

    def test_opponents_show_only_as_many_backs_as_their_melds_allow(self) -> None:
        scene = build(board({"left": {"melds": (pon(source="P1"), pon(source="P1"))}}))
        backs = [
            item
            for item in scene.items
            if isinstance(item, SceneStanding) and item.group == "hand:left"
        ]
        self.assertEqual(7, len(backs))

    def test_spectator_shows_the_hand_at_the_deciding_seat(self) -> None:
        scene = build(board(hand_position="top"), (), large_hand=False)
        self.assertEqual(14, len(tiles(scene, "hand:top")))
        self.assertEqual([], tiles(scene, "hand:bottom"))


class ActionPanelTest(unittest.TestCase):
    def test_pass_is_always_last_and_the_rest_keep_the_given_order(self) -> None:
        options = (
            pass_action(0),
            action(1, title="チー"),
            action(2, title="ロン", kind="win"),
        )
        self.assertEqual(
            [("1", 1), ("2", 2), ("P", 0)],
            [(key, entry.option_index) for key, entry in action_keys(options)],
        )

    def test_buttons_show_the_melded_tiles_and_mark_the_called_one(self) -> None:
        chi = action(3, title="チー", tiles=("4m", "5m", "6m"), called="5m")
        scene = build(board(drawn_tile=None), (chi, pass_action(4)))

        shown = tiles(scene, "action:3")
        self.assertEqual(["4m", "5m", "6m"], [item.label for item in shown])
        self.assertEqual("highlight", shown[1].variant)
        self.assertEqual([3, 4], [hit.option_index for hit in scene.hits])

    def test_keyboard_order_visits_hand_tiles_then_buttons_once(self) -> None:
        value = board(hand_tiles=("1m", "1m", "2m"), drawn_tile="3m")
        actions = (action(9, title="立直", kind="riichi"), *discard_actions(value))
        self.assertEqual((0, 1, 2, 9), choice_order(value, actions))

    def test_viewer_scenes_offer_no_clickable_area(self) -> None:
        value = board()
        scene = build(value, discard_actions(value), large_hand=False)
        self.assertEqual((), scene.hits)


class CenterTest(unittest.TestCase):
    def texts(self, scene: Scene) -> list[str]:
        return [item.text for item in scene.items if isinstance(item, SceneText)]

    def test_round_facts_and_scores_are_shown(self) -> None:
        texts = self.texts(build(board(honba=2, riichi_sticks=1)))
        for expected in ("東1局", "2本場  供託 1", "残り 60", "25,000", "P3"):
            with self.subTest(expected=expected):
                self.assertIn(expected, texts)

    def test_unrevealed_dora_slots_stay_face_down(self) -> None:
        labels = [item.label for item in tiles(build(board()), "dora")]
        self.assertEqual(["3p", None, None, None, None], labels)

    def test_point_differences_replace_only_the_other_scores(self) -> None:
        value = board({"left": {"score": 31_000}, "top": {"score": 20_000}})
        texts = self.texts(build(value, show_point_difference=True))
        self.assertIn("+6,000", texts)
        self.assertIn("-5,000", texts)
        self.assertIn("25,000", texts)

    def test_a_pending_riichi_stick_is_fainter_than_an_established_one(self) -> None:
        def opacity(label: str) -> float:
            scene = build(board({"top": {"riichi": label}}))
            return next(
                item.opacity
                for item in scene.items
                if isinstance(item, ScenePanel) and item.group == "riichi:top"
            )

        self.assertLess(opacity("宣言中"), opacity("立直"))

    def test_an_announcement_leaves_the_newest_discards_visible(self) -> None:
        for position in TABLE_POSITIONS:
            with self.subTest(position=position):
                value = board({position: {"river": (river_tile(latest=True),) * 18}})
                scene = build(value, announcements=(Announcement(position, "リーチ"),))
                bubble = group_box(scene, "announcement")
                river = group_box(scene, f"river:{position}")
                assert bubble is not None and river is not None
                across = min(bubble[2], river[2]) - max(bubble[0], river[0])
                down = min(bubble[3], river[3]) - max(bubble[1], river[1])
                self.assertFalse(across > scene.unit * 0.9 and down > scene.unit * 0.9)


if __name__ == "__main__":
    unittest.main()
