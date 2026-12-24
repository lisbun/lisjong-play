"""ブラウザ版の卓が、Tk版と同じ寸法・同じ盤面の値を使うことを固定する。"""

import json
import re
import unittest
from dataclasses import asdict, fields

from lisjong_play.gui_model import (
    KAKAN_LABEL,
    RIICHI_ESTABLISHED_LABEL,
    TABLE_POSITIONS,
    GuiBoardView,
    GuiMeldView,
    GuiRiverTile,
    GuiSeatView,
)
from lisjong_play.html_board import (
    BOARD_CSS,
    BOARD_MARKUP,
    BOARD_SCRIPT,
    board_tile_labels,
    script_safe_json,
)
from lisjong_play.replay_html import _HTML_TEMPLATE as REPLAY_TEMPLATE
from lisjong_play.replay_html import _SCRIPT as REPLAY_SCRIPT
from lisjong_play.riichilab_html import _HTML_TEMPLATE as LIVE_TEMPLATE
from lisjong_play.riichilab_html import _SCRIPT as LIVE_SCRIPT
from lisjong_play.table_scene import (
    TABLE_PROPORTIONS,
    SceneOptions,
    ScenePanel,
    build_table_scene,
)
from tests._board_fixtures import board, pon, river_tile


class SharedGeometryTest(unittest.TestCase):
    def test_the_script_carries_the_shared_proportions(self) -> None:
        literal = re.search(r"const P = (\{.*?\});", BOARD_SCRIPT)
        assert literal is not None
        values = json.loads(literal.group(1))

        self.assertEqual(RIICHI_ESTABLISHED_LABEL, values.pop("riichiEstablished"))
        self.assertEqual(KAKAN_LABEL, values.pop("kakan"))
        self.assertEqual(TABLE_PROPORTIONS, values)

    def test_the_script_uses_only_defined_proportions(self) -> None:
        used = set(re.findall(r"\bP\.(\w+)", BOARD_SCRIPT))
        self.assertLessEqual(used, {*TABLE_PROPORTIONS, "riichiEstablished", "kakan"})

    def test_no_placeholder_is_left_in_the_shared_parts(self) -> None:
        for name, text in (("css", BOARD_CSS), ("script", BOARD_SCRIPT)):
            with self.subTest(part=name):
                self.assertEqual([], re.findall(r"__[A-Z_]+__", text))
        self.assertEqual(["__HAND_CAPTION__"], re.findall(r"__[A-Z_]+__", BOARD_MARKUP))

    def test_the_shared_box_holds_the_whole_tk_table(self) -> None:
        """同じ比率の画面なら、Tk版の卓も同じ大きさで収まる。

        Tk版は余った高さを上下へ等分するため、中心は最大でその半分だけ下がる。
        """
        unit = 50
        scene = build_table_scene(
            board(),
            (),
            width=round(TABLE_PROPORTIONS["width"] * unit),
            height=round(TABLE_PROPORTIONS["height"] * unit),
            options=SceneOptions(),
        )
        center = next(
            item
            for item in scene.items
            if isinstance(item, ScenePanel) and item.group == "center"
        )
        self.assertEqual(unit, scene.unit)
        self.assertAlmostEqual(
            TABLE_PROPORTIONS["centerY"],
            (center.y + center.height / 2) / unit,
            delta=0.2,
        )


class BoardFieldTest(unittest.TestCase):
    """scriptが読む項目名を、JSONの元になるdataclassと突き合わせる。"""

    def test_every_field_the_script_reads_exists(self) -> None:
        known = {
            field.name
            for model in (GuiBoardView, GuiSeatView, GuiMeldView, GuiRiverTile)
            for field in fields(model)
        }
        read = {
            name
            for name in re.findall(
                r"\b(?:board|source|seat|anchor|meld|cell|c|other)\.(\w+)", BOARD_SCRIPT
            )
            if "_" in name
        }
        self.assertGreater(len(read), 12)
        self.assertLessEqual(read, known)

    def test_every_position_has_its_own_direction(self) -> None:
        for position in TABLE_POSITIONS:
            with self.subTest(position=position):
                rule = re.search(rf"\.pos-{position}[^{{]*\{{([^}}]*)\}}", BOARD_CSS)
                assert rule is not None
                self.assertIn("--dx", rule.group(1))

    def test_all_shown_tiles_are_listed_for_embedding(self) -> None:
        value = board(
            {"left": {"melds": (pon("發", "P1"),), "river": (river_tile("9p"),)}},
            dora_indicators=("3p",),
            hand_tiles=("1m",),
            drawn_tile="5sr",
        )
        self.assertEqual({"3p", "1m", "5sr", "發", "9p"}, set(board_tile_labels(value)))

    def test_a_board_survives_the_script_safe_encoding(self) -> None:
        value = asdict(board(decision_label="</script><b>&\u2028\u2029"))
        text = script_safe_json(value)
        self.assertNotRegex(text, "[<>&\u2028\u2029]")
        self.assertEqual(json.loads(json.dumps(value)), json.loads(text))


class PageWiringTest(unittest.TestCase):
    def test_every_element_the_scripts_look_up_exists_once(self) -> None:
        for name, template, script in (
            ("replay", REPLAY_TEMPLATE, REPLAY_SCRIPT),
            ("live", LIVE_TEMPLATE, LIVE_SCRIPT),
        ):
            page = template.replace("__BOARD__", BOARD_MARKUP)
            wanted = set(
                re.findall(
                    r'(?:getElementById|byId)\("([\w-]+)"\)', BOARD_SCRIPT + script
                )
            )
            self.assertGreater(len(wanted), 4)
            for element in wanted:
                with self.subTest(page=name, element=element):
                    self.assertEqual(1, page.count(f'id="{element}"'))

    def test_strings_are_never_inserted_as_markup(self) -> None:
        for script in (BOARD_SCRIPT, REPLAY_SCRIPT, LIVE_SCRIPT):
            for name in ("innerHTML", "outerHTML", "insertAdjacentHTML", "eval("):
                self.assertNotIn(name, script)


if __name__ == "__main__":
    unittest.main()
