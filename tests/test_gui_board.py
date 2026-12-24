"""共有rendererを、Tkの代役で検証する。配置そのものは`test_table_scene`が見る。"""

import unittest
from unittest.mock import Mock

from lisjong_play.gui_board import (
    GUI_RIVER_LEGEND,
    GuiBoardRenderer,
    SpriteStore,
    emphasize_same_kind,
)
from lisjong_play.table_scene import (
    Scene,
    SceneHit,
    SceneOptions,
    SceneTile,
    build_table_scene,
)
from lisjong_play.tile_images import TileImageAssetError
from tests._board_fixtures import (
    FakePhotoImage,
    action,
    board,
    discard_actions,
    fake_tk,
    pass_action,
    river_tile,
)

SIZE = (1040, 760)


class RendererCase(unittest.TestCase):
    def setUp(self) -> None:
        self.selected: list[int] = []
        self.commands: list[str] = []
        self.background: list[bool] = []

    def renderer(self, *, interactive: bool = True) -> GuiBoardRenderer:
        callbacks = (
            {
                "on_select_action": self.selected.append,
                "on_command": self.commands.append,
                "on_background_click": lambda: self.background.append(True),
            }
            if interactive
            else {}
        )
        renderer = GuiBoardRenderer(fake_tk(), Mock(), **callbacks)
        renderer.canvas.resize(*SIZE)
        return renderer

    def center_of(self, renderer: GuiBoardRenderer, option_index: int):
        hit = next(h for h in renderer._hits if h.option_index == option_index)
        return hit.x + hit.width // 2, hit.y + hit.height // 2


class SelectionTest(RendererCase):
    def test_clicking_a_tile_reports_its_original_option_index(self) -> None:
        renderer = self.renderer()
        value = board()
        renderer.render_board(value, discard_actions(value, start=5))

        renderer.canvas.click(*self.center_of(renderer, 7))

        self.assertEqual([7], self.selected)

    def test_clicking_a_button_reports_its_original_option_index(self) -> None:
        renderer = self.renderer()
        renderer.render_board(
            board(drawn_tile=None), (action(3, title="ポン"), pass_action(4))
        )

        renderer.canvas.click(*self.center_of(renderer, 4))

        self.assertEqual([4], self.selected)

    def test_a_viewer_without_callbacks_ignores_every_click(self) -> None:
        renderer = self.renderer(interactive=False)
        value = board()
        renderer.render_board(value, discard_actions(value))
        for hit in renderer._hits:
            renderer.canvas.click(hit.x + 1, hit.y + 1)
            renderer.canvas.move(hit.x + 1, hit.y + 1)

        self.assertEqual("", renderer.canvas.cursor)
        self.assertIsNone(renderer.selected_option)

    def test_a_board_without_actions_offers_nothing_to_click(self) -> None:
        renderer = self.renderer()
        renderer.render_board(board())

        renderer.canvas.click(SIZE[0] // 2, SIZE[1] - 40)

        self.assertEqual([], self.selected)
        self.assertEqual([True], self.background)

    def test_confirmation_requires_a_second_click_on_the_same_tile(self) -> None:
        renderer = self.renderer()
        renderer.confirm_discards = True
        value = board()
        renderer.render_board(value, discard_actions(value))
        first, second = self.center_of(renderer, 0), self.center_of(renderer, 1)

        renderer.canvas.click(*first)
        renderer.canvas.click(*second)
        self.assertEqual([], self.selected)
        self.assertEqual(1, renderer.selected_option)

        renderer.canvas.click(*second)
        self.assertEqual([1], self.selected)

    def test_confirmation_is_cancelled_by_clicking_elsewhere(self) -> None:
        renderer = self.renderer()
        renderer.confirm_discards = True
        value = board()
        renderer.render_board(value, discard_actions(value))
        tile = self.center_of(renderer, 0)

        renderer.canvas.click(*tile)
        renderer.canvas.click(2, 2)
        renderer.canvas.click(*tile)

        self.assertEqual([], self.selected)
        self.assertEqual([], self.background)

    def test_buttons_never_need_a_second_click(self) -> None:
        renderer = self.renderer()
        renderer.confirm_discards = True
        renderer.render_board(board(drawn_tile=None), (action(0), pass_action(1)))

        renderer.canvas.click(*self.center_of(renderer, 0))

        self.assertEqual([0], self.selected)

    def test_arrow_movement_wraps_and_starts_from_the_travelling_side(self) -> None:
        renderer = self.renderer()
        value = board(hand_tiles=("1m", "2m"), drawn_tile="3m")
        renderer.render_board(value, discard_actions(value))

        seen = []
        for step in (-1, 1, 1, -1):
            renderer.move_selection(step)
            seen.append(renderer.selected_option)

        self.assertEqual([2, 0, 1, 0], seen)

    def test_hovering_selects_a_tile_and_leaving_clears_it(self) -> None:
        renderer = self.renderer()
        value = board()
        renderer.render_board(value, discard_actions(value))

        renderer.canvas.move(*self.center_of(renderer, 2))
        self.assertEqual(
            (2, "hand2"), (renderer.selected_option, renderer.canvas.cursor)
        )

        renderer.canvas.bindings["<Leave>"](Mock())
        self.assertIsNone(renderer.selected_option)

    def test_rejects_non_callable_handlers(self) -> None:
        for name in ("on_select_action", "on_command", "on_background_click"):
            with self.subTest(name=name), self.assertRaises(TypeError):
                GuiBoardRenderer(fake_tk(), Mock(), **{name: "no"})


class OverlayTest(RendererCase):
    def overlay(self, width: int, height: int) -> Scene:
        return Scene(
            width, height, 10, (), (SceneHit(0, 0, 50, 50, command="continue"),)
        )

    def test_an_overlay_blocks_the_table_behind_it(self) -> None:
        renderer = self.renderer()
        value = board()
        renderer.render_board(value, discard_actions(value))
        tile = self.center_of(renderer, 0)

        renderer.show_overlay(self.overlay)
        renderer.canvas.click(*tile)
        renderer.canvas.click(10, 10)

        self.assertTrue(renderer.overlay_visible)
        self.assertEqual([], self.selected)
        self.assertEqual(["continue"], self.commands)

        renderer.show_overlay(None)
        renderer.canvas.click(*tile)
        self.assertEqual([0], self.selected)


class DrawingTest(RendererCase):
    def test_nothing_is_drawn_before_the_canvas_has_a_size(self) -> None:
        renderer = GuiBoardRenderer(fake_tk(), Mock())
        renderer.render_board(board())
        self.assertEqual([], renderer.canvas.items)

        renderer.canvas.resize(*SIZE)
        self.assertIn("東1局", renderer.canvas.texts())

    def test_a_message_replaces_the_previous_board(self) -> None:
        renderer = self.renderer()
        renderer.render_board(board())
        renderer.show_message("牌譜を開いてください。")

        self.assertIsNone(renderer.board)
        self.assertEqual(["牌譜を開いてください。"], renderer.canvas.texts())

    def test_resizing_is_debounced_to_one_redraw(self) -> None:
        renderer = self.renderer()
        renderer.render_board(board())
        for width in (1000, 1010, 1020):
            renderer.canvas.resize(width, 700)

        self.assertEqual(3, len(renderer.canvas.scheduled))
        self.assertEqual([1, 2], renderer.canvas.cancelled)

    def test_pointing_at_the_center_shows_point_differences(self) -> None:
        renderer = self.renderer()
        renderer.render_board(board({"left": {"score": 31_000}}))
        left, top, right, bottom = renderer._center_box

        renderer.canvas.move((left + right) // 2, (top + bottom) // 2)
        self.assertIn("+6,000", renderer.canvas.texts())

        renderer.canvas.move(1, 1)
        self.assertIn("31,000", renderer.canvas.texts())

    def test_unchanged_options_do_not_redraw(self) -> None:
        renderer = self.renderer()
        renderer.render_board(board(), options=SceneOptions(prompt="A"))
        before = renderer.canvas.items
        renderer.update_options(prompt="A")
        self.assertIs(before, renderer.canvas.items)


class EmphasisTest(unittest.TestCase):
    def test_same_kind_includes_red_fives_but_never_the_own_hand(self) -> None:
        value = board(
            {"top": {"river": (river_tile("5pr"), river_tile("6p"))}},
            dora_indicators=("5p",),
        )
        scene = emphasize_same_kind(
            build_table_scene(value, (), width=SIZE[0], height=SIZE[1]), "5p"
        )
        marked = [
            (item.group, item.label)
            for item in scene.items
            if isinstance(item, SceneTile) and item.variant == "highlight"
        ]
        self.assertEqual([("dora", "5p"), ("river:top", "5pr")], sorted(marked))


class SpriteStoreTest(unittest.TestCase):
    def store(self, capacity: int = 10) -> SpriteStore:
        return SpriteStore(fake_tk(), Mock(), capacity=capacity)

    def test_the_same_sprite_is_composed_once(self) -> None:
        store = self.store()
        first = store.tile("1m", 20, 0, "normal")
        created = FakePhotoImage.created

        self.assertIs(first, store.tile("1m", 20, 0, "normal"))
        self.assertEqual(created, FakePhotoImage.created)

    def test_direction_size_and_state_are_different_sprites(self) -> None:
        store = self.store()
        images = {
            id(store.tile("1m", *key))
            for key in (
                (20, 0, "normal"),
                (20, 1, "normal"),
                (24, 0, "normal"),
                (20, 0, "tsumogiri"),
            )
        }
        self.assertEqual(4, len(images))

    def test_the_oldest_sprites_are_dropped_at_capacity(self) -> None:
        store = self.store(capacity=2)
        for width in (20, 22, 24):
            store.tile(None, width, 0, "normal")
        self.assertEqual(2, len(store))

    def test_an_unknown_tile_label_fails_closed(self) -> None:
        with self.assertRaises(TileImageAssetError):
            self.store().tile("10z", 20, 0, "normal")


class LegendTest(unittest.TestCase):
    def test_the_legend_explains_every_mark_in_the_river(self) -> None:
        for word in ("ツモ切り", "立直宣言牌", "鳴かれた牌", "直前の打牌"):
            with self.subTest(word=word):
                self.assertIn(word, GUI_RIVER_LEGEND)


if __name__ == "__main__":
    unittest.main()
