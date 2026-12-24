"""卓の描画testが共有する、合成の盤面・選択肢・Tkの代役。"""

from dataclasses import replace
from typing import Any
from unittest.mock import Mock

from lisjong_play.gui_model import (
    TABLE_POSITIONS,
    ActionKind,
    ActionStyle,
    GuiActionView,
    GuiBoardView,
    GuiMeldView,
    GuiRiverTile,
    GuiSeatView,
    TablePosition,
)

NAMES = ("P1", "P2", "P3", "P4")
_WINDS = ("東", "南", "西", "北")
HAND = ("1m", "2m", "3m", "4p", "5p", "5pr", "6p", "7s", "8s", "9s", "東", "白", "中")


def river_tile(
    tile: str = "1m",
    *,
    tsumogiri: bool = False,
    riichi: bool = False,
    called_by: str | None = None,
    latest: bool = False,
) -> GuiRiverTile:
    return GuiRiverTile(tile, tsumogiri, riichi, called_by, latest)


def seat(position: TablePosition, **changes: Any) -> GuiSeatView:
    index = TABLE_POSITIONS.index(position)
    base = GuiSeatView(
        position=position,
        label=f"{NAMES[index]}（{_WINDS[index]}家）",
        score=25_000,
        riichi="",
        melds=(),
        river=(),
        name=NAMES[index],
        wind=_WINDS[index],
        is_dealer=index == 0,
    )
    return replace(base, **changes)


def board(
    seats: dict[TablePosition, dict[str, Any]] | None = None, **changes: Any
) -> GuiBoardView:
    overrides = seats or {}
    base = GuiBoardView(
        round_label="東1局 0本場",
        decision_label="自摸番",
        center_detail="供託 0本 / 残り山 60枚",
        dora_indicators=("3p",),
        seats=tuple(
            seat(position, **overrides.get(position, {}))
            for position in TABLE_POSITIONS
        ),
        hand_tiles=HAND,
        drawn_tile="3p",
        round_name="東1局",
        live_wall_remaining=60,
        active_position="bottom",
        dora_tiles=("4p",),
    )
    return replace(base, **changes)


def pon(tile: str = "東", source: str = "P2") -> GuiMeldView:
    return GuiMeldView("ポン", (tile,) * 3, source, tile)


def action(
    option_index: int,
    *,
    style: ActionStyle = "action",
    kind: ActionKind = "call",
    title: str = "ポン",
    tile: str | None = None,
    tiles: tuple[str, ...] = (),
    called: str | None = None,
) -> GuiActionView:
    return GuiActionView(option_index, title, style, tile, kind, title, tiles, called)


def pass_action(option_index: int) -> GuiActionView:
    return action(option_index, style="pass", kind="pass", title="パス")


def discard_actions(
    value: GuiBoardView, *, start: int = 0
) -> tuple[GuiActionView, ...]:
    """手牌の種類ごとの打牌と、ツモ切り。"""
    actions = [
        action(start + index, style="discard", kind="discard", title="打牌", tile=label)
        for index, label in enumerate(dict.fromkeys(value.hand_tiles))
    ]
    if value.drawn_tile is not None:
        actions.append(
            action(
                start + len(actions),
                style="tsumogiri",
                kind="discard",
                title="ツモ切り",
                tile=value.drawn_tile,
            )
        )
    return tuple(actions)


class FakeCanvas:
    """`tk.Canvas`の代役。描いた部品とbindを記録する。"""

    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        self.bindings: dict[str, Any] = {}
        self.items: list[tuple[str, dict[str, Any]]] = []
        self.scheduled: list[tuple[int, Any]] = []
        self.cancelled: list[Any] = []
        self.cursor = ""
        self.tk = Mock()

    def bind(self, sequence: str, handler: Any) -> None:
        self.bindings[sequence] = handler

    def delete(self, tag: str) -> None:
        self.items = [item for item in self.items if item[1].get("tags") != tag]

    def _create(self, kind: str, *coords: Any, **options: Any) -> None:
        self.items.append((kind, {"coords": coords, **options}))

    def create_text(self, *coords: Any, **options: Any) -> None:
        self._create("text", *coords, **options)

    def create_image(self, *coords: Any, **options: Any) -> None:
        self._create("image", *coords, **options)

    def create_rectangle(self, *coords: Any, **options: Any) -> None:
        self._create("rectangle", *coords, **options)

    def tag_lower(self, _tag: str) -> None:
        return None

    def configure(self, **options: Any) -> None:
        self.cursor = options.get("cursor", self.cursor)

    def after(self, delay: int, callback: Any) -> int:
        self.scheduled.append((delay, callback))
        return len(self.scheduled)

    def after_cancel(self, job: Any) -> None:
        self.cancelled.append(job)

    def focus_set(self) -> None:
        return None

    def pack(self, **_options: Any) -> None:
        return None

    # -- test操作 ---------------------------------------------------------

    def resize(self, width: int, height: int) -> None:
        self.bindings["<Configure>"](Mock(width=width, height=height))

    def move(self, x: float, y: float) -> None:
        self.bindings["<Motion>"](Mock(x=x, y=y))

    def click(self, x: float, y: float) -> None:
        self.bindings["<Button-1>"](Mock(x=x, y=y))

    def texts(self) -> list[str]:
        return [options["text"] for kind, options in self.items if kind == "text"]


class FakePhotoImage:
    """`tk.PhotoImage`の代役。牌画像の読込みには小さな白い画像を返す。"""

    created = 0

    def __init__(self, **options: Any) -> None:
        type(self).created += 1
        self.options = options

    def data(self, *, format: str, background: str) -> bytes:
        assert (format, background) == ("ppm", "#ffffff")
        return b"P6\n8 12\n255\n" + b"\xff" * (8 * 12 * 3)


def fake_tk() -> Mock:
    tk = Mock()
    tk.Canvas = FakeCanvas
    tk.PhotoImage = FakePhotoImage
    return tk
