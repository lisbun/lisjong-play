"""開始・結果・操作説明の画面が、小さい画面でも収まり、押せる場所を持つことを固定する。"""

import unittest
from dataclasses import replace
from itertools import combinations

from lisjong_play.gui import OPPONENT_CARDS
from lisjong_play.gui_board import GUI_RIVER_LEGEND
from lisjong_play.gui_result import (
    GuiMatchResultView,
    GuiRankLine,
    GuiRoundResultView,
    GuiScoreLine,
    GuiWinView,
)
from lisjong_play.overlay_scene import (
    COMMAND_CONTINUE,
    COMMAND_MENU,
    COMMAND_NEW_SEED,
    COMMAND_REPLAY_SEED,
    COMMAND_SHOW_TABLE,
    HELP_LINES,
    build_help_scene,
    build_match_result_scene,
    build_round_result_scene,
    build_start_scene,
    seed_field_rect,
)
from lisjong_play.session import OPPONENT_CHOICES
from lisjong_play.table_scene import Scene, SceneText, SceneTile, item_bounds
from tests._board_fixtures import pon

SIZES = ((640, 560), (900, 620), (1040, 760), (1900, 1000))


def win(name: str = "P1", *, yaku: int = 3, melds: int = 0) -> GuiWinView:
    return GuiWinView(
        name=name,
        label=f"{name}（東家）",
        method="ロン",
        source="P2",
        hand_tiles=("1m",) * (13 - 3 * melds),
        winning_tile="5pr",
        melds=tuple(pon() for _ in range(melds)),
        yaku=tuple((f"役{index}", "1翻") for index in range(yaku)),
        value="3翻 40符",
        limit="",
        points="5,200点",
        other_interpretations=1,
    )


def result(*wins: GuiWinView, has_next: bool = True) -> GuiRoundResultView:
    return GuiRoundResultView(
        title="東1局 0本場",
        headline="ロン" if wins else "流局",
        detail="P2 が放銃" if wins else "全員ノーテン",
        wins=wins,
        dora_indicators=("1m",) * 5,
        ura_indicators=("9s",) * 5,
        scores=tuple(
            GuiScoreLine(name, f"{name}（東家）", 25_000, delta, 25_000 + delta, "聴牌")
            for name, delta in (("P1", 5_200), ("P2", -5_200), ("P3", 0), ("P4", 0))
        ),
        has_next_round=has_next,
    )


MATCH = GuiMatchResultView(
    "最終局終了",
    tuple(
        GuiRankLine(rank, name, 25_000, "+0.0")
        for rank, name in enumerate(("P3", "P1", "P4", "P2"), start=1)
    ),
)


def texts(scene: Scene) -> list[str]:
    return [item.text for item in scene.items if isinstance(item, SceneText)]


class OverlayGeometryTest(unittest.TestCase):
    def scenes(self, width: int, height: int):
        yield "start", build_start_scene(OPPONENT_CARDS, "combined", width, height)
        yield "help", build_help_scene(GUI_RIVER_LEGEND, width, height)
        yield "draw", build_round_result_scene(result(), width, height)
        yield "match", build_match_result_scene(MATCH, width, height, own_name="P1")
        for yaku, melds in ((1, 0), (12, 0), (3, 4)):
            hands = tuple(win(name, yaku=yaku, melds=melds) for name in ("P1", "P3"))
            yield (
                f"win-{yaku}-{melds}",
                build_round_result_scene(result(*hands), width, height),
            )

    def test_every_screen_fits_the_window(self) -> None:
        for size in SIZES:
            for name, scene in self.scenes(*size):
                with self.subTest(size=size, screen=name):
                    for item in scene.items:
                        left, top, right, bottom = item_bounds(item)
                        self.assertTrue(
                            left >= 0
                            and top >= 0
                            and right <= size[0] + 1
                            and bottom <= size[1] + 1,
                            f"{item} is outside {size}",
                        )

    def test_clickable_areas_never_overlap(self) -> None:
        for size in SIZES:
            for name, scene in self.scenes(*size):
                for a, b in combinations(scene.hits, 2):
                    with self.subTest(
                        size=size, screen=name, pair=(a.command, b.command)
                    ):
                        across = min(a.x + a.width, b.x + b.width) - max(a.x, b.x)
                        down = min(a.y + a.height, b.y + b.height) - max(a.y, b.y)
                        self.assertFalse(across > 0 and down > 0)

    def test_the_seed_field_does_not_cover_a_button(self) -> None:
        for size in SIZES:
            x, y, width, height = seed_field_rect(*size)
            scene = build_start_scene(OPPONENT_CARDS, "minimal", *size)
            for hit in scene.hits:
                with self.subTest(size=size, command=hit.command):
                    across = min(x + width, hit.x + hit.width) - max(x, hit.x)
                    down = min(y + height, hit.y + hit.height) - max(y, hit.y)
                    self.assertFalse(across > 0 and down > 0)


class RoundResultSceneTest(unittest.TestCase):
    def test_the_first_win_shows_hand_yaku_and_payment(self) -> None:
        scene = build_round_result_scene(result(win(melds=1)), 1040, 760)

        shown = texts(scene)
        for expected in ("役0", "役2", "5,200点", "30,200", "+5,200", "±0"):
            with self.subTest(expected=expected):
                self.assertIn(expected, shown)
        self.assertIn("ほか1通り", " ".join(shown))
        groups = [item.group for item in scene.items if isinstance(item, SceneTile)]
        self.assertEqual(
            (10, 1, 3),
            tuple(groups.count(f"win-{g}") for g in ("hand", "tile", "meld")),
        )

    def test_several_winners_can_be_switched(self) -> None:
        hands = (win("P1"), win("P3"))
        scene = build_round_result_scene(result(*hands), 1040, 760, win_index=1)

        self.assertIn("ロン  P3（東家）", texts(scene))
        self.assertEqual(
            {"win:0", "win:1", COMMAND_CONTINUE, COMMAND_SHOW_TABLE},
            {hit.command for hit in scene.hits},
        )

    def test_a_win_without_details_shows_only_the_known_facts(self) -> None:
        bare = replace(win(), winning_tile=None, hand_tiles=(), yaku=(), points="")
        scene = build_round_result_scene(result(bare), 1040, 760)
        self.assertEqual([], [i for i in scene.items if isinstance(i, SceneTile)])

    def test_the_last_round_leads_to_the_final_result(self) -> None:
        shown = texts(build_round_result_scene(result(has_next=False), 1040, 760))
        self.assertIn("最終結果へ", shown)
        self.assertNotIn("次の局へ", shown)


class OtherScreenTest(unittest.TestCase):
    def test_match_result_names_the_own_rank(self) -> None:
        scene = build_match_result_scene(MATCH, 1040, 760, own_name="P1")
        self.assertIn("あなたは 2位", texts(scene))
        self.assertEqual(
            {COMMAND_NEW_SEED, COMMAND_REPLAY_SEED, COMMAND_MENU},
            {hit.command for hit in scene.hits},
        )

    def test_every_supported_opponent_has_a_card(self) -> None:
        self.assertEqual(OPPONENT_CHOICES, tuple(card.key for card in OPPONENT_CARDS))

    def test_help_lists_every_key_and_the_river_legend(self) -> None:
        shown = texts(build_help_scene(GUI_RIVER_LEGEND, 1040, 760))
        for keys, _ in HELP_LINES:
            self.assertIn(keys, shown)
        for entry in GUI_RIVER_LEGEND.split(" / "):
            self.assertIn(entry, shown)


if __name__ == "__main__":
    unittest.main()
