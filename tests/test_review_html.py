import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from typing import get_args
from unittest.mock import patch

from lisjong.policy_contract import InternalAction

from lisjong_play.review_html import (
    PAYLOAD_ELEMENT_ID,
    default_output_path,
    main,
    render_review_html,
)
from lisjong_play.review_source import (
    _ACTION_CATEGORIES,
    ReviewLoadError,
    build_review_timeline,
    load_review_timeline,
)
from tests._review_fixtures import ATTRIBUTION, DISPLAY_NAME, document, record

_HAS_ARENA_READER = (
    importlib.util.find_spec("lisjong_arena.riichilab_review") is not None
)


class ReviewTimelineTest(unittest.TestCase):
    def setUp(self) -> None:
        self.timeline = build_review_timeline(record())

    def test_agreement_keeps_not_evaluated_apart_from_the_same_action(self) -> None:
        frames = self.timeline.frames
        self.assertEqual(
            [frame.agreement for frame in frames],
            ["different", "different", "same_tile", "exact", "not_evaluated"],
        )
        self.assertEqual(frames[4].agreement_text, "評価なし（時間上限を超えた）")
        self.assertEqual(frames[4].policy_text, "評価なし")
        self.assertIn("同じ手: 1件", self.timeline.summary_text)
        self.assertIn("別の手: 2件", self.timeline.summary_text)
        self.assertIn("評価なし: 1件", self.timeline.summary_text)

    def test_efficiency_and_difference_come_from_the_record(self) -> None:
        first, reaction, *_rest, not_evaluated = self.timeline.frames
        self.assertEqual(first.actual_text, "打牌 白")
        self.assertEqual(first.policy_text, "打牌 東")
        self.assertEqual(first.actual_efficiency.shanten_text, "2向聴")
        self.assertEqual(first.actual_efficiency.ukeire_count, 3)
        self.assertEqual(first.policy_efficiency.ukeire_count, 4)
        self.assertIn("向聴数 +1 / 受入 -1枚", first.difference_text)
        self.assertIsNone(reaction.actual_efficiency)
        self.assertEqual(reaction.difference_text, "")
        self.assertIsNotNone(not_evaluated.actual_efficiency)
        self.assertEqual(not_evaluated.difference_text, "")

    def test_categories_cover_the_actual_and_the_reference_action(self) -> None:
        self.assertEqual(
            [frame.categories for frame in self.timeline.frames],
            [("discard",), ("call", "pass"), ("discard",), ("riichi",), ("discard",)],
        )

    def test_rounds_mark_the_deal_in_and_show_missing_scores_as_unknown(self) -> None:
        first, last = self.timeline.rounds
        self.assertTrue(first.is_deal_in)
        self.assertEqual((first.label, first.delta_text), ("東1局 0本場", "-8,000点"))
        self.assertIn("放銃 P2", first.detail_text)
        self.assertFalse(last.is_deal_in)
        self.assertEqual((last.first_frame_index, last.delta_text), (3, "不明"))
        self.assertIn("終了点: 不明", last.detail_text)
        self.assertIn("順位: 不明", self.timeline.summary_text)
        self.assertIn("最終点: 不明", self.timeline.summary_text)

    def test_other_hands_stay_out_of_the_board(self) -> None:
        source = record()
        for answer in source.document["answers"]["decisions"]:
            for hand in answer["other_hands"]:
                hand["concealed_tiles"] = []
        changed = build_review_timeline(source)
        self.assertEqual(
            [frame.board for frame in self.timeline.frames],
            [frame.board for frame in changed.frames],
        )
        self.assertEqual(
            [(hand.seat, hand.tiles) for hand in self.timeline.frames[0].other_hands],
            [("P1", ("5sr",)), ("P3", ("5sr",)), ("P4", ("5sr",))],
        )

    def test_end_game_scores_carry_their_reservation(self) -> None:
        note = "精算を含むかは確認できていません"
        source = record()
        source.document["answers"]["rounds"][1].update(
            end_scores=[33000, 17000, 25000, 25000],
            end_scores_source="end_game",
            subject_score_delta=0,
        )
        first, last = build_review_timeline(source).rounds
        self.assertNotIn(note, first.detail_text)
        self.assertIn(note, last.detail_text)
        self.assertNotIn(note, self.timeline.rounds[1].detail_text)

    def test_unreadable_runtime_is_shown_as_unknown(self) -> None:
        source = record()
        source.document["runtime"] = {"dependencies": "new"}
        text = build_review_timeline(source).source_text
        self.assertIn("lisjong: 不明", text)
        self.assertIn("lisjong-arena: 不明", text)

    def test_unresolved_decisions_are_reported(self) -> None:
        source = record()
        source.document["unresolved"] = {"synthetic": 2}
        self.assertIn("2件あります", build_review_timeline(source).summary_text)

    def test_inconsistent_or_unknown_values_are_rejected(self) -> None:
        def wrong_round(source):
            source.document["answers"]["rounds"][0]["honba"] = 3

        def unknown_action(source):
            source.decisions[0].actual_action = object()

        def unknown_result(source):
            source.document["answers"]["rounds"][0]["subject_result"] = "new"

        def unknown_agreement(source):
            source.decisions[0].value["policy_choice"]["agreement"] = "new"

        def unknown_reason(source):
            source.decisions[4].value["policy_choice"]["reason"] = "new"

        def no_decisions(source):
            source.decisions = ()
            source.document["answers"]["decisions"] = []

        for change in (
            wrong_round,
            unknown_action,
            unknown_result,
            unknown_agreement,
            unknown_reason,
            no_decisions,
        ):
            with self.subTest(change.__name__):
                source = record()
                change(source)
                with self.assertRaises(ReviewLoadError):
                    build_review_timeline(source)

    def test_every_internal_action_has_a_category(self) -> None:
        self.assertEqual(
            set(_ACTION_CATEGORIES), set(get_args(InternalAction.__value__))
        )


class ReviewHtmlTest(unittest.TestCase):
    def setUp(self) -> None:
        self.timeline = build_review_timeline(record())
        self.html = render_review_html(self.timeline)

    def _payload(self) -> dict:
        match = re.search(
            rf'<script type="application/json" id="{PAYLOAD_ELEMENT_ID}">(.*?)</script>',
            self.html,
            re.DOTALL,
        )
        return json.loads(match.group(1))

    def test_payload_matches_the_timeline_and_is_not_markup(self) -> None:
        payload = self._payload()
        self.assertEqual(
            payload["frames"], json.loads(json.dumps(asdict(self.timeline)))["frames"]
        )
        self.assertIn(DISPLAY_NAME, payload["summary_text"])
        self.assertNotIn(DISPLAY_NAME, self.html)
        self.assertEqual(self.html.count("</script>"), 2)

    def test_page_never_loads_external_resources(self) -> None:
        self.assertIn("default-src 'none'; img-src data:", self.html)
        self.assertIsNone(re.search(r'(?:src|href)="', self.html))
        self.assertIsNone(re.search(r"\b(?:fetch|XMLHttpRequest)\b", self.html))
        self.assertIsNone(re.search(r"__[A-Z_]+__", self.html))

    def test_every_displayed_tile_has_an_image(self) -> None:
        payload = self._payload()
        for label in ("5sr", "9m", "5mr"):
            self.assertTrue(payload["tiles"][label].startswith("data:image/png"))

    def test_other_hands_start_hidden(self) -> None:
        self.assertIn('<div id="other-hands" hidden></div>', self.html)
        self.assertIn("let revealed = false;", self.html)

    def test_source_and_license_are_shown_without_judging_the_player(self) -> None:
        text = self._payload()["source_text"]
        for expected in (
            ATTRIBUTION,
            "合成の変更表示",
            "CC-BY-4.0",
            "合成の再配布条件",
            "https://riichi.dev/terms",
            "synthetic-policy",
            "synthetic-digest",
            "synthetic-lisjong",
            "synthetic-arena",
        ):
            self.assertIn(expected, text)
        for word in ("悪手", "ミス", "正着", "最善"):
            self.assertNotIn(word, self.html)


class ReviewCliTest(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "record.json"
        self.output = default_output_path(self.path)
        self.lines: list[str] = []

    def _main(self, *arguments: str, loader=lambda _path: record()) -> int:
        return main(
            [str(self.path), *arguments],
            writer=self.lines.append,
            timeline_loader=lambda path: load_review_timeline(path, loader=loader),
        )

    def test_writes_beside_the_record_and_keeps_an_existing_file(self) -> None:
        self.assertEqual(self._main(), 0)
        self.assertEqual(self.output.parent, self.path.parent)
        first = self.output.read_text(encoding="utf-8")
        self.output.write_text("keep", encoding="utf-8")
        self.assertEqual(self._main(), 1)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "keep")
        self.assertEqual(self._main("--overwrite"), 0)
        self.assertEqual(self.output.read_text(encoding="utf-8"), first)

    def _assert_record_is_kept(self, record_path: Path, *arguments: str) -> None:
        before = self.path.read_bytes()
        self.lines.clear()
        code = main(
            [str(record_path), *arguments, "--overwrite"],
            writer=self.lines.append,
            timeline_loader=lambda path: load_review_timeline(
                path, loader=lambda _path: record()
            ),
        )
        self.assertEqual(code, 1)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertIn("入力のレビュー記録と同じfile", self.lines[0])

    def test_overwrite_never_replaces_the_record_itself(self) -> None:
        self.path.write_text("original", encoding="utf-8")
        relative = os.path.join(self.path.parent, "missing", "..", self.path.name)
        (self.path.parent / "missing").mkdir()
        self._assert_record_is_kept(self.path, "-o", str(self.path))
        self._assert_record_is_kept(self.path, "-o", relative)

    def test_overwrite_never_replaces_a_record_named_html(self) -> None:
        self.path = self.path.with_suffix(".html")
        self.path.write_text("original", encoding="utf-8")
        self._assert_record_is_kept(self.path)

    def test_overwrite_never_replaces_an_alias_of_the_record(self) -> None:
        self.path.write_text("original", encoding="utf-8")
        for name, link in (("hard", os.link), ("symbolic", os.symlink)):
            with self.subTest(name):
                alias = self.path.with_name(f"{name}.html")
                try:
                    link(self.path, alias)
                except OSError as error:
                    self.skipTest(f"linkを作れない環境: {error}")
                self._assert_record_is_kept(self.path, "-o", str(alias))
                self._assert_record_is_kept(alias, "-o", str(self.path))

    def test_overwrite_still_replaces_another_file(self) -> None:
        self.path.write_text("original", encoding="utf-8")
        self.output.write_text("old", encoding="utf-8")
        self.assertEqual(self._main("--overwrite"), 0)
        self.assertIn("<!DOCTYPE html>", self.output.read_text(encoding="utf-8"))
        self.assertEqual(self.path.read_text(encoding="utf-8"), "original")

    def test_a_rejected_record_writes_nothing(self) -> None:
        def reject(_path):
            raise ValueError("unsupported review schema version: 2")

        self.assertEqual(self._main(loader=reject), 1)
        self.assertFalse(self.output.exists())
        self.assertIn("unsupported review schema version", self.lines[0])

    def test_an_arena_without_the_reader_is_explained(self) -> None:
        blocked = {"lisjong_arena.riichilab_review.record": None}
        with patch.dict(sys.modules, blocked):
            code = main([str(self.path)], writer=self.lines.append)
        self.assertEqual(code, 1)
        self.assertFalse(self.output.exists())
        self.assertIn("#663", self.lines[0])


@unittest.skipUnless(_HAS_ARENA_READER, "lisjong-arena #663のreaderがない環境")
class ArenaReaderContractTest(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "record.json"

    def _write(self, value: dict) -> None:
        self.path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def test_the_strict_reader_gives_the_same_view(self) -> None:
        self._write(document())
        self.assertEqual(
            load_review_timeline(self.path), build_review_timeline(record())
        )

    def test_unknown_formats_write_nothing(self) -> None:
        for change in ({"schema_version": 2}, {"schema": "other"}, {"extra": 1}):
            with self.subTest(change):
                self._write({**document(), **change})
                lines: list[str] = []
                self.assertEqual(main([str(self.path)], writer=lines.append), 1)
                self.assertFalse(default_output_path(self.path).exists())

    def test_unknown_effective_tiles_are_explained(self) -> None:
        # Arenaのreaderは、有効牌の種類と数字の範囲までは検査しない。
        for change in ({"category": "new"}, {"rank": 10}):
            with self.subTest(change):
                value = document()
                discards = value["decisions"][0]["efficiency"]["discards"]
                discards[0]["effective_tiles"][0].update(change)
                self._write(value)
                lines: list[str] = []
                self.assertEqual(main([str(self.path)], writer=lines.append), 1)
                self.assertIn("未知の牌", lines[0])
                self.assertFalse(default_output_path(self.path).exists())

    def test_works_when_native_modules_cannot_be_loaded(self) -> None:
        self._write(document())
        script = (
            "import sys\n"
            "sys.modules['riichienv'] = None\n"
            "sys.modules['_lisjong_native'] = None\n"
            "from lisjong_play.review_html import main\n"
            "raise SystemExit(main([sys.argv[1]]))\n"
        )
        result = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", script, str(self.path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertTrue(default_output_path(self.path).exists())


if __name__ == "__main__":
    unittest.main()
