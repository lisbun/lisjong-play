"""4つのTk画面が共有する、1枚のCanvasへ卓を描くrenderer。

`GuiBoardView`とsceneだけを入力とし、source(live engine / persisted record /
RiichiLab)を知らない。配置は`table_scene`、牌画像の合成は`tile_art`が持ち、
ここはTkへの描画・hover・clickの受け渡しだけを行う。
"""

from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any

from lisjong_play.gui_model import GuiActionView, GuiBoardView
from lisjong_play.table_scene import (
    TEXT_LIGHT,
    TEXT_MUTED,
    Scene,
    SceneHit,
    SceneItem,
    SceneOptions,
    ScenePanel,
    SceneRing,
    SceneStanding,
    SceneText,
    SceneTile,
    build_table_scene,
    choice_order,
    item_bounds,
)
from lisjong_play.tile_art import (
    Raster,
    TileVariant,
    compose_fade,
    compose_felt,
    compose_panel,
    compose_standing_tile,
    compose_tile,
    encode_png,
    halve,
    hex_color,
    raster_from_ppm,
)
from lisjong_play.tile_images import TILE_ASSET_FILENAMES, TileImageRegistry

FELT_COLOR = "#1d5a49"
_FELT_TILE_SIZE = 160
_SHADE = hex_color("#04140f")
_IMAGE_CAPACITY = 1200
_RESIZE_DELAY_MS = 70
_PRELOAD_DELAY_MS = 12
GUI_RIVER_LEGEND = (
    "灰色の牌 = ツモ切り / 横向き = 立直宣言牌 / 薄い牌 = 鳴かれた牌 / 枠 = 直前の打牌"
)


def load_face(tk: Any, master: Any, path: str) -> Raster:
    """vendored牌画像を、白地へ合成した150x200の絵柄として読む。

    PNGの復号はTkへ任せ、縮小は2x2平均で行う。
    """
    photo = tk.PhotoImage(master=master, file=path)
    return halve(halve(raster_from_ppm(photo.data(format="ppm", background="#ffffff"))))


class SpriteStore:
    """表示size・向き・状態ごとの画像を合成し、使った順に保持する。

    Tkの`PhotoImage`はPython側の参照が消えると表示も消える。表示中の画像は
    rendererも参照を持つため、ここで古いものを捨てても卓から消えない。
    """

    def __init__(
        self, tk: Any, master: Any, *, capacity: int = _IMAGE_CAPACITY
    ) -> None:
        self._tk = tk
        self._master = master
        self._capacity = capacity
        self._faces = TileImageRegistry(lambda path: load_face(tk, master, path))
        self._images: OrderedDict[tuple, Any] = OrderedDict()

    def __len__(self) -> int:
        return len(self._images)

    def _image(self, key: tuple, compose: Callable[[], Raster]) -> Any:
        image = self._images.get(key)
        if image is None:
            image = self._tk.PhotoImage(
                master=self._master, data=encode_png(compose()), format="png"
            )
            self._images[key] = image
            while len(self._images) > self._capacity:
                self._images.popitem(last=False)
        else:
            self._images.move_to_end(key)
        return image

    def preload(self, label: str) -> None:
        self._faces.get(label)

    def tile(
        self, label: str | None, width: int, quarter_turns: int, variant: TileVariant
    ) -> Any:
        """未知のlabelは別の牌へ落とさず、`TileImageAssetError`のまま失敗する。"""
        face = None if label is None else self._faces.get(label)
        return self._image(
            ("tile", label, width, quarter_turns, variant),
            lambda: compose_tile(
                face, width, quarter_turns=quarter_turns, variant=variant
            ),
        )

    def standing(self, width: int, quarter_turns: int) -> Any:
        return self._image(
            ("standing", width, quarter_turns),
            lambda: compose_standing_tile(width, quarter_turns=quarter_turns),
        )

    def panel(self, item: ScenePanel) -> Any:
        key = (item.width, item.height, item.radius, item.top, item.bottom)
        return self._image(
            ("panel", *key, item.border, item.opacity),
            lambda: compose_panel(
                item.width,
                item.height,
                radius=item.radius,
                top=item.top,
                bottom=item.bottom,
                border=item.border,
                opacity=item.opacity,
            ),
        )

    def felt(self) -> Any:
        return self._image(
            ("felt",), lambda: compose_felt(_FELT_TILE_SIZE, hex_color(FELT_COLOR))
        )

    def fade(self, width: int, height: int, alphas: tuple[int, int], *, vertical: bool):
        return self._image(
            ("fade", width, height, alphas, vertical),
            lambda: compose_fade(width, height, _SHADE, alphas, vertical=vertical),
        )


def emphasize_same_kind(scene: Scene, label: str) -> Scene:
    """卓上に見えている同じ種類の牌を強調する。赤牌は通常牌と同じ種類に扱う。"""
    kind = label.removesuffix("r")

    def emphasize(item: SceneItem) -> SceneItem:
        if (
            isinstance(item, SceneTile)
            and item.label is not None
            and item.group.startswith(("river:", "meld:", "dora"))
            and item.label.removesuffix("r") == kind
        ):
            return replace(item, variant="highlight")
        return item

    return replace(scene, items=tuple(emphasize(item) for item in scene.items))


@dataclass(frozen=True)
class _Shown:
    board: GuiBoardView
    actions: tuple[GuiActionView, ...]
    options: SceneOptions


class GuiBoardRenderer:
    """卓・手牌・操作button・結果画面を1枚のCanvasへ描く共有renderer。

    `on_select_action`を渡さないviewerでは、牌もbuttonもclickに反応しない。
    """

    def __init__(
        self,
        tk: Any,
        parent: Any,
        *,
        on_select_action: Callable[[int], None] | None = None,
        on_command: Callable[[str], None] | None = None,
        on_background_click: Callable[[], None] | None = None,
        font_family: str = "TkDefaultFont",
    ) -> None:
        for name, callback in (
            ("on_select_action", on_select_action),
            ("on_command", on_command),
            ("on_background_click", on_background_click),
        ):
            if callback is not None and not callable(callback):
                raise TypeError(f"{name} must be callable or None")
        self._tk = tk
        self._on_select_action = on_select_action
        self._on_command = on_command
        self._on_background_click = on_background_click
        self._font_family = font_family
        self.canvas = tk.Canvas(
            parent,
            background=FELT_COLOR,
            highlightthickness=0,
            borderwidth=0,
            width=640,
            height=480,
        )
        self.sprites = SpriteStore(tk, self.canvas)
        #: Trueなら、手牌は1回目のclickで選択、2回目のclickで打牌する。
        self.confirm_discards = False
        self._shown: _Shown | None = None
        self._message = ""
        self._overlay: Callable[[int, int], Scene] | None = None
        self._hits: tuple[SceneHit, ...] = ()
        self._images: list[Any] = []
        self._background: Any = None
        self._background_size = (0, 0)
        self._resize_job: Any = None
        self._armed_option: int | None = None
        self._size = (0, 0)
        self._center_box = (0, 0, 0, 0)
        self._pointer_in_center = False
        self.canvas.bind("<Configure>", self._on_configure)
        self.canvas.bind("<Motion>", self._on_motion)
        self.canvas.bind("<Leave>", self._on_leave)
        self.canvas.bind("<Button-1>", self._on_click)

    # -- 表示内容 -----------------------------------------------------------

    @property
    def board(self) -> GuiBoardView | None:
        return None if self._shown is None else self._shown.board

    @property
    def selected_option(self) -> int | None:
        return None if self._shown is None else self._shown.options.selected_option

    def render_board(
        self,
        board: GuiBoardView,
        actions: Sequence[GuiActionView] = (),
        *,
        options: SceneOptions | None = None,
    ) -> None:
        self._shown = _Shown(board, tuple(actions), options or SceneOptions())
        self._armed_option = None
        self.redraw()

    def update_options(self, **changes: Any) -> None:
        """盤面はそのままに、見せ方だけを変えて描き直す。"""
        shown = self._shown
        if shown is None:
            return
        options = replace(shown.options, **changes)
        if options == shown.options:
            return
        self._shown = replace(shown, options=options)
        self.redraw()

    @property
    def actions(self) -> tuple[GuiActionView, ...]:
        return () if self._shown is None else self._shown.actions

    def move_selection(self, step: int) -> None:
        """左右keyで選択肢を1つ動かす。未選択なら進む向きの端から始める。"""
        shown = self._shown
        if shown is None:
            return
        order = choice_order(shown.board, shown.actions)
        if not order:
            return
        self._armed_option = None
        selected = shown.options.selected_option
        if selected in order:
            index = (order.index(selected) + step) % len(order)
        else:
            index = 0 if step > 0 else len(order) - 1
        self.select_option(order[index])

    def select_option(self, option_index: int | None) -> None:
        self.update_options(selected_option=option_index)

    def show_message(self, text: str) -> None:
        """盤面を消し、卓の中央へ案内だけを出す。"""
        self._shown = None
        self._message = text
        self.redraw()

    def show_overlay(self, build: Callable[[int, int], Scene] | None) -> None:
        """卓の上へ重ねる画面。表示中は背後の牌を操作できない。"""
        self._overlay = build
        self.redraw()

    @property
    def overlay_visible(self) -> bool:
        return self._overlay is not None

    # -- 描画 ---------------------------------------------------------------

    def redraw(self) -> None:
        width, height = self._size
        if width < 2 or height < 2:
            return
        images: list[Any] = []
        self.canvas.delete("scene")
        self._draw_background(width, height)
        hits: tuple[SceneHit, ...] = ()
        shown = self._shown
        if shown is not None:
            scene = build_table_scene(
                shown.board,
                shown.actions,
                width=width,
                height=height,
                options=replace(
                    shown.options, show_point_difference=self._pointer_in_center
                ),
            )
            self._center_box = next(
                item_bounds(item)
                for item in scene.items
                if isinstance(item, ScenePanel) and item.group == "center"
            )
            label = self._selected_label(shown)
            if label is not None:
                scene = emphasize_same_kind(scene, label)
            self._draw(scene, images)
            hits = scene.hits
        elif self._message and self._overlay is None:
            self._draw_message(width, height)
        if self._overlay is not None:
            overlay = self._overlay(width, height)
            self._draw(overlay, images)
            hits = overlay.hits
        self._hits = hits
        # 新しい画像を描き終えてから古い参照を手放し、表示の途切れを防ぐ。
        self._images = images

    def _selected_label(self, shown: _Shown) -> str | None:
        selected = shown.options.selected_option
        for action in shown.actions:
            if action.option_index == selected:
                return action.tile_label
        return None

    def _draw_background(self, width: int, height: int) -> None:
        if self._background_size == (width, height):
            return
        self.canvas.delete("background")
        felt = self._tk.PhotoImage(master=self.canvas, width=width, height=height)
        # `copy -to`は指定範囲が元画像より大きいとき、継ぎ目なく繰り返す。
        self.canvas.tk.call(
            felt, "copy", self.sprites.felt(), "-to", 0, 0, width, height
        )
        images = [felt]
        self.canvas.create_image(0, 0, image=felt, anchor="nw", tags="background")
        band = max(24, min(width, height) // 6)
        for x, y, w, h, alphas, vertical in (
            (0, 0, width, band, (95, 0), True),
            (0, height - band, width, band, (0, 110), True),
            (0, 0, band, height, (85, 0), False),
            (width - band, 0, band, height, (0, 85), False),
        ):
            fade = self.sprites.fade(w, h, alphas, vertical=vertical)
            images.append(fade)
            self.canvas.create_image(x, y, image=fade, anchor="nw", tags="background")
        self.canvas.tag_lower("background")
        self._background = images
        self._background_size = (width, height)

    def _draw_message(self, width: int, height: int) -> None:
        self.canvas.create_text(
            width // 2,
            height // 2,
            text=self._message,
            fill=TEXT_MUTED,
            font=(self._font_family, -max(14, height // 34)),
            justify="center",
            tags="scene",
        )

    def _draw(self, scene: Scene, images: list[Any]) -> None:
        canvas = self.canvas
        for item in scene.items:
            if isinstance(item, SceneText):
                canvas.create_text(
                    item.x,
                    item.y,
                    text=item.text,
                    fill=item.color or TEXT_LIGHT,
                    font=(
                        self._font_family,
                        -item.size,
                        "bold" if item.bold else "normal",
                    ),
                    anchor=item.anchor,
                    angle=item.angle,
                    tags="scene",
                )
                continue
            if isinstance(item, SceneRing):
                canvas.create_rectangle(
                    item.x,
                    item.y,
                    item.x + item.width,
                    item.y + item.height,
                    outline=item.color,
                    width=item.thickness,
                    tags="scene",
                )
                continue
            if isinstance(item, SceneTile):
                image = self.sprites.tile(
                    item.label, item.width, item.quarter_turns, item.variant
                )
            elif isinstance(item, SceneStanding):
                image = self.sprites.standing(item.width, item.quarter_turns)
            else:
                image = self.sprites.panel(item)
            images.append(image)
            canvas.create_image(item.x, item.y, image=image, anchor="nw", tags="scene")

    # -- 入力 ---------------------------------------------------------------

    def _on_configure(self, event: Any) -> None:
        """window resize中は毎回合成し直さず、止まってから描き直す。"""
        size = (int(event.width), int(event.height))
        if size == self._size:
            return
        first = self._size == (0, 0)
        self._size = size
        if first:
            self.redraw()
            return
        if self._resize_job is not None:
            self.canvas.after_cancel(self._resize_job)
        self._resize_job = self.canvas.after(_RESIZE_DELAY_MS, self._finish_resize)

    def _finish_resize(self) -> None:
        self._resize_job = None
        self.redraw()

    def _hit(self, x: float, y: float) -> SceneHit | None:
        for hit in reversed(self._hits):
            if hit.contains(x, y):
                return hit
        return None

    def _is_active(self, hit: SceneHit) -> bool:
        if hit.command is not None:
            return self._on_command is not None
        return self._on_select_action is not None

    def _on_motion(self, event: Any) -> None:
        hit = self._hit(event.x, event.y)
        if hit is not None and not self._is_active(hit):
            hit = None
        self.canvas.configure(cursor="hand2" if hit is not None else "")
        self._track_center(event.x, event.y)
        if self._overlay is not None or self._armed_option is not None:
            return
        if hit is not None and hit.option_index is not None:
            self.select_option(hit.option_index)
        elif self._shown is not None and self._on_select_action is not None:
            self.select_option(None)

    def _track_center(self, x: float, y: float) -> None:
        """中央の情報欄へ重ねている間だけ、点数を自分との差で見せる。"""
        left, top, right, bottom = self._center_box
        inside = (
            self._shown is not None
            and self._overlay is None
            and left <= x < right
            and top <= y < bottom
        )
        if inside != self._pointer_in_center:
            self._pointer_in_center = inside
            self.redraw()

    def _on_leave(self, _event: Any) -> None:
        self._track_center(-1, -1)
        if self._overlay is None and self._armed_option is None:
            self.select_option(None)

    def _on_click(self, event: Any) -> None:
        # 選択欄などからfocusを戻し、keyでの操作を続けられるようにする。
        self.canvas.focus_set()
        hit = self._hit(event.x, event.y)
        if hit is None or not self._is_active(hit):
            if self._armed_option is not None:
                self._armed_option = None
                self.select_option(None)
            elif self._on_background_click is not None:
                self._on_background_click()
            return
        if hit.command is not None:
            assert self._on_command is not None
            self._on_command(hit.command)
            return
        assert hit.option_index is not None and self._on_select_action is not None
        if (
            self.confirm_discards
            and hit.group == "hand"
            and self._armed_option != hit.option_index
        ):
            self._armed_option = hit.option_index
            self.select_option(hit.option_index)
            return
        self._on_select_action(hit.option_index)

    # -- 先読み -------------------------------------------------------------

    def preload_faces(self) -> None:
        """操作を止めないよう、牌の絵柄をidle時に1枚ずつ読んでおく。"""
        pending = iter(TILE_ASSET_FILENAMES)

        def load_next() -> None:
            label = next(pending, None)
            if label is None:
                return
            self.sprites.preload(label)
            self.canvas.after(_PRELOAD_DELAY_MS, load_next)

        self.canvas.after(_PRELOAD_DELAY_MS, load_next)
