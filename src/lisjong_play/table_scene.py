"""`GuiBoardView`を、Tk非依存の描画部品(scene)へ配置するlayout計算。

live Human Play / Replay / Spectator / RiichiLab liveのどのsourceでも、卓は
ここで一度だけ配置される。結果は座標の決まった部品の列なので、重なりや
はみ出しをdisplayなしで検証できる。

座標系
------
卓の中心を原点とし、各席について「本人から見て右」をs、「中央から本人へ
向かう外側」をtとする席local座標で1席分だけを配置する。画面座標へは席の
向きに応じて90度ずつ回して写すため、4席の配置規則が食い違わない。

合法性・得点・進行はここで判断しない。押せる牌とbuttonは、渡された
`GuiActionView`に対応するものだけである。
"""

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, TypeAlias

from lisjong_play.gui_model import (
    KAKAN_LABEL,
    RIICHI_ESTABLISHED_LABEL,
    TABLE_POSITIONS,
    ActionKind,
    GuiActionView,
    GuiBoardView,
    GuiMeldView,
    GuiSeatView,
    TablePosition,
)
from lisjong_play.tile_art import (
    TILE_ASPECT,
    TILE_DEPTH,
    Color,
    TileMetrics,
    TileVariant,
    hex_color,
    standing_size,
    tile_metrics,
)

RIVER_ROW_SIZE = 6
RIVER_ROWS = 3
FULL_HAND_TILES = 13
DORA_SLOTS = 5

# 卓の縦横に必要な長さを、河牌1枚の幅(unit)で表したもの。
_CENTER_HALF = 3.15
_STICK_GAP = 0.5
_ROW_PITCH = 1.51
_RIVER_END = _CENTER_HALF + _STICK_GAP + RIVER_ROWS * _ROW_PITCH
_HAND_START = _RIVER_END + 0.12
_SEAT_BAND = 1.74
_SEAT_EDGE = _HAND_START + _SEAT_BAND
_ACTION_ROW = 1.62
_CAPTION_ROW = 1.3
_HAND_LIFT = 0.3
_HAND_WIDTH = 1.68
_MARGIN = 0.22
_SMALL_TILE = 0.8
_OPEN_HAND_TILE = 0.92

#: HTML版の卓(`html_board`)が同じ比率で並べるための寸法。単位は同じくunit。
#: 幅は手前の手牌14枚、高さは手前の手牌までを含む卓全体に合わせてある。
TABLE_PROPORTIONS: dict[str, float] = {
    "width": 25.2,
    "height": 23.5,
    "centerY": round(_MARGIN + _SEAT_EDGE, 3),
    "centerHalf": _CENTER_HALF,
    "stickGap": _STICK_GAP,
    "rowPitch": _ROW_PITCH,
    "riverRows": RIVER_ROWS,
    "riverEnd": round(_RIVER_END, 3),
    "handStart": round(_HAND_START, 3),
    "seatBand": _SEAT_BAND,
    "seatEdge": round(_SEAT_EDGE, 3),
    "actionRow": _ACTION_ROW,
    "handLift": _HAND_LIFT,
    "handWidth": _HAND_WIDTH,
    "smallTile": _SMALL_TILE,
    "openHandTile": _OPEN_HAND_TILE,
    "tileAspect": TILE_ASPECT,
    "tileDepth": TILE_DEPTH,
    "fullHand": FULL_HAND_TILES,
    "doraSlots": DORA_SLOTS,
}

# 画面が広くても牌が大きくなりすぎない上限と、読める下限(px)。
MAX_UNIT = 88
MIN_UNIT = 14

TEXT_LIGHT = "#f3f1e7"
TEXT_MUTED = "#a9c4b8"
TEXT_DARK = "#2a2418"
ACCENT = "#f2c14e"
RIICHI_RED = "#d8453a"
CENTER_TOP = hex_color("#16302a")
CENTER_BOTTOM = hex_color("#0f2420")
CENTER_BORDER = hex_color("#3c6a5b")
_STRIP = hex_color("#21463c")
_STRIP_ACTIVE = hex_color("#f2c14e")
_CHIP = hex_color("#47705f")
_CHIP_DEALER = hex_color("#c4473c")
_STICK = hex_color("#f7f4ea")
_STICK_DOT = hex_color("#d8322a")

TextAnchor = Literal["center", "w", "e", "n", "s", "nw", "ne", "sw", "se"]


class SceneError(ValueError):
    """sceneを組み立てられない入力や画面sizeの場合。"""


@dataclass(frozen=True)
class SceneTile:
    """牌1枚。`(x, y)`は牌面の左上で、厚みは下へはみ出す。"""

    label: str | None
    x: int
    y: int
    width: int
    quarter_turns: int = 0
    variant: TileVariant = "normal"
    group: str = ""
    option_index: int | None = None


@dataclass(frozen=True)
class SceneStanding:
    """他家の伏せた手牌1枚。枚数は公開された副露の数だけから決まる。"""

    x: int
    y: int
    width: int
    quarter_turns: int
    group: str = ""


@dataclass(frozen=True)
class ScenePanel:
    x: int
    y: int
    width: int
    height: int
    radius: float
    top: Color
    bottom: Color
    border: Color | None = None
    opacity: float = 1.0
    group: str = ""


@dataclass(frozen=True)
class SceneText:
    x: int
    y: int
    text: str
    size: int
    color: str = TEXT_LIGHT
    bold: bool = False
    anchor: TextAnchor = "center"
    angle: int = 0
    group: str = ""


@dataclass(frozen=True)
class SceneRing:
    """直前の打牌などを囲む枠線。"""

    x: int
    y: int
    width: int
    height: int
    color: str = ACCENT
    thickness: int = 2
    group: str = ""


SceneItem: TypeAlias = SceneTile | SceneStanding | ScenePanel | SceneText | SceneRing


@dataclass(frozen=True)
class SceneHit:
    """clickできる矩形。`option_index`か`command`のどちらか一方を持つ。"""

    x: int
    y: int
    width: int
    height: int
    option_index: int | None = None
    command: str | None = None
    group: str = ""

    def contains(self, x: float, y: float) -> bool:
        return self.x <= x < self.x + self.width and self.y <= y < self.y + self.height


@dataclass(frozen=True)
class Scene:
    width: int
    height: int
    unit: int
    items: tuple[SceneItem, ...]
    hits: tuple[SceneHit, ...] = ()


@dataclass(frozen=True)
class Announcement:
    """鳴き・立直などを席の前へ短く出す見出し。"""

    position: TablePosition
    text: str


@dataclass(frozen=True)
class SceneOptions:
    """盤面の事実を変えない、見せ方だけの指定。

    `large_hand`は手前の手牌を操作できる大きさにするか。AI同士の観戦では
    4席を同じ大きさで見せるためFalseにする。
    """

    large_hand: bool = True
    selected_option: int | None = None
    announcements: tuple[Announcement, ...] = ()
    prompt: str = ""
    show_point_difference: bool = False


def display_units(text: str) -> float:
    """文字幅の概算(em)。fontを測らずにlayoutするため、広めに見積もる。"""
    return sum(
        1.0 if unicodedata.east_asian_width(char) in {"W", "F"} else 0.6
        for char in text
    )


def text_width(text: str, size: int) -> int:
    return round(display_units(text) * size)


def fit_text_size(text: str, size: int, width: float) -> int:
    """指定幅へ収まる文字size。読めなくなる前に7pxで止める。"""
    units = display_units(text)
    if units <= 0 or units * size <= width:
        return size
    return max(7, int(width / units))


def item_bounds(item: SceneItem) -> tuple[int, int, int, int]:
    """部品が占める矩形`(left, top, right, bottom)`。牌の厚みを含む。"""
    if isinstance(item, SceneTile):
        metrics = tile_metrics(item.width)
        across, down = metrics.footprint(item.quarter_turns)
        return (item.x, item.y, item.x + across, item.y + down + metrics.depth)
    if isinstance(item, SceneStanding):
        across, down = standing_size(item.width, item.quarter_turns)
        return (item.x, item.y, item.x + across, item.y + down)
    if isinstance(item, SceneText):
        across, down = text_width(item.text, item.size), item.size
        if item.angle % 180:
            across, down = down, across
        left, top = item.x, item.y
        if "e" in item.anchor and item.anchor != "center":
            left -= across
        elif "w" not in item.anchor:
            left -= across // 2
        if item.anchor in ("s", "sw", "se"):
            top -= down
        elif item.anchor in ("center", "w", "e"):
            top -= down // 2
        return (left, top, left + across, top + down)
    return (item.x, item.y, item.x + item.width, item.y + item.height)


def table_unit(width: int, height: int, *, large_hand: bool) -> int:
    """卓全体が収まる最大の河牌幅。"""
    if width < 1 or height < 1:
        raise SceneError("scene size must be positive")
    if large_hand:
        hand = _HAND_WIDTH * 1.36 + 0.3
        rows = 2 * _MARGIN + _SEAT_EDGE + _RIVER_END + _ACTION_ROW + _HAND_LIFT + hand
        rows += 0.2
    else:
        rows = 2 * (_SEAT_EDGE + _MARGIN) + _CAPTION_ROW
    columns = 2 * (_SEAT_EDGE + _MARGIN)
    unit = int(min(width / columns, height / rows))
    return max(MIN_UNIT, min(MAX_UNIT, unit))


class _SeatFrame:
    """席local座標を画面座標へ写す。"""

    def __init__(self, center: tuple[int, int], position: TablePosition) -> None:
        self.center = center
        self.position: TablePosition = position
        self.turns = TABLE_POSITIONS.index(position)

    def point(self, s: float, t: float) -> tuple[int, int]:
        x, y = self.center
        return (
            (round(x + s), round(y + t)),
            (round(x + t), round(y - s)),
            (round(x - s), round(y - t)),
            (round(x - t), round(y + s)),
        )[self.turns]

    def rect(
        self, s: float, t: float, along: int, outward: int
    ) -> tuple[int, int, int, int]:
        """local矩形の画面上の`(x, y, width, height)`。sizeは丸め誤差で変えない。"""
        x, y = self.center
        if self.turns == 0:
            return (round(x + s), round(y + t), along, outward)
        if self.turns == 1:
            return (round(x + t), round(y - s) - along, outward, along)
        if self.turns == 2:
            return (round(x - s) - along, round(y - t) - outward, along, outward)
        return (round(x - t) - outward, round(y + s), outward, along)


class _SceneBuilder:
    def __init__(
        self, board: GuiBoardView, width: int, height: int, options: SceneOptions
    ) -> None:
        positions = tuple(seat.position for seat in board.seats)
        if sorted(positions) != sorted(TABLE_POSITIONS):
            raise SceneError("board must contain exactly one seat per position")
        self.board = board
        self.width = width
        self.height = height
        self.options = options
        self.unit = table_unit(width, height, large_hand=options.large_hand)
        self.items: list[SceneItem] = []
        self.hits: list[SceneHit] = []
        self.names = {seat.name: seat.position for seat in board.seats if seat.name}
        self.tile = tile_metrics(self.unit)

        unit = self.unit
        if options.large_hand:
            hand = tile_metrics(round(unit * _HAND_WIDTH))
            self.hand_height = hand.height + hand.depth
            used = (
                _SEAT_EDGE + _RIVER_END + _ACTION_ROW + _HAND_LIFT + 2 * _MARGIN
            ) * unit + self.hand_height
        else:
            self.hand_height = 0
            used = (2 * (_SEAT_EDGE + _MARGIN) + _CAPTION_ROW) * unit
        top = max(0.0, (height - used) / 2) + (_MARGIN + _SEAT_EDGE) * unit
        self.center = (width // 2, round(top))

    def u(self, value: float) -> int:
        return round(value * self.unit)

    def frame(self, position: TablePosition) -> _SeatFrame:
        return _SeatFrame(self.center, position)

    # -- 中央 ---------------------------------------------------------------

    def add_center(self) -> None:
        board, u = self.board, self.u
        x, y = self.center
        half = u(_CENTER_HALF)
        self.items.append(
            ScenePanel(
                x - half,
                y - half,
                2 * half,
                2 * half,
                self.unit * 0.35,
                CENTER_TOP,
                CENTER_BOTTOM,
                border=CENTER_BORDER,
                group="center",
            )
        )
        name = board.round_name or board.round_label
        self.items.append(
            SceneText(
                x,
                y - u(1.42),
                name,
                fit_text_size(name, u(0.92), u(4.2)),
                bold=True,
                group="center",
            )
        )
        detail = f"{board.honba}本場  供託 {board.riichi_sticks}"
        if not board.round_name:
            detail = board.center_detail
        self.items.append(
            SceneText(
                x,
                y - u(0.66),
                detail,
                fit_text_size(detail, u(0.46), u(4.2)),
                color=TEXT_MUTED,
                group="center",
            )
        )
        self._add_dora(x, y - u(0.28))
        if board.live_wall_remaining is not None:
            wall = f"残り {board.live_wall_remaining}"
            self.items.append(
                SceneText(
                    x,
                    y + u(1.42),
                    wall,
                    u(0.56),
                    bold=True,
                    group="center",
                )
            )
        for seat in board.seats:
            self._add_score_strip(seat)

    def _add_dora(self, x: int, y: int) -> None:
        """王牌の表示牌5枚分。まだ公開されていない位置は裏向きで示す。"""
        width = max(8, self.u(0.78))
        count = max(DORA_SLOTS, len(self.board.dora_indicators))
        left = x - width * count // 2
        for index in range(count):
            revealed = index < len(self.board.dora_indicators)
            self.items.append(
                SceneTile(
                    self.board.dora_indicators[index] if revealed else None,
                    left + index * width,
                    y,
                    width,
                    group="dora",
                )
            )

    def _add_score_strip(self, seat: GuiSeatView) -> None:
        frame, u = self.frame(seat.position), self.u
        active = self.board.active_position == seat.position
        x, y, w, h = frame.rect(-u(2.45), u(2.2), 2 * u(2.45), u(0.78))
        fill = _STRIP_ACTIVE if active else _STRIP
        self.items.append(
            ScenePanel(
                x, y, w, h, self.unit * 0.2, fill, fill, group=f"score:{seat.position}"
            )
        )
        # 対面の文字は逆さにすると読めないので、正立のまま置く。
        angle = (0, 90, 0, 270)[frame.turns]
        side = -1 if frame.turns == 2 else 1
        color = TEXT_DARK if active else TEXT_LIGHT
        middle = u(2.59)
        chip = u(0.62)
        cx, cy = frame.point(side * -u(2.06), middle)
        chip_fill = _CHIP_DEALER if seat.is_dealer else _CHIP
        self.items.append(
            ScenePanel(
                cx - chip // 2,
                cy - chip // 2,
                chip,
                chip,
                self.unit * 0.14,
                chip_fill,
                chip_fill,
                group=f"score:{seat.position}",
            )
        )
        wind = seat.wind or "-"
        self.items.append(
            SceneText(
                cx,
                cy,
                wind,
                u(0.44),
                bold=True,
                angle=angle,
                group=f"score:{seat.position}",
            )
        )
        nx, ny = frame.point(side * -u(1.26), middle)
        self.items.append(
            SceneText(
                nx,
                ny,
                seat.name or seat.label,
                fit_text_size(seat.name or seat.label, u(0.46), u(0.9)),
                color=color if active else TEXT_MUTED,
                angle=angle,
                group=f"score:{seat.position}",
            )
        )
        sx, sy = frame.point(side * u(0.72), middle)
        self.items.append(
            SceneText(
                sx,
                sy,
                self._score_text(seat),
                u(0.6),
                color=color,
                bold=True,
                angle=angle,
                group=f"score:{seat.position}",
            )
        )
        if seat.riichi:
            self._add_riichi_stick(frame, seat)

    def _score_text(self, seat: GuiSeatView) -> str:
        if self.options.show_point_difference and seat.position != "bottom":
            own = next(s.score for s in self.board.seats if s.position == "bottom")
            return f"{seat.score - own:+,}"
        return f"{seat.score:,}"

    def _add_riichi_stick(self, frame: _SeatFrame, seat: GuiSeatView) -> None:
        u = self.u
        length, thick = u(3.6), max(4, u(0.2))
        middle = u(_CENTER_HALF + _STICK_GAP / 2)
        x, y, w, h = frame.rect(-length // 2, middle - thick // 2, length, thick)
        self.items.append(
            ScenePanel(
                x,
                y,
                w,
                h,
                thick / 2,
                _STICK,
                _STICK,
                # 宣言中(成立前)は薄く出し、成立した立直棒と区別する。
                opacity=1.0 if seat.riichi == RIICHI_ESTABLISHED_LABEL else 0.5,
                group=f"riichi:{seat.position}",
            )
        )
        dot = max(3, u(0.13))
        px, py = frame.point(0, middle)
        self.items.append(
            ScenePanel(
                px - dot // 2,
                py - dot // 2,
                dot,
                dot,
                dot / 2,
                _STICK_DOT,
                _STICK_DOT,
                group=f"riichi:{seat.position}",
            )
        )

    # -- 河 -----------------------------------------------------------------

    def add_river(self, seat: GuiSeatView) -> None:
        frame, unit, tile = self.frame(seat.position), self.unit, self.tile
        start = -3.0 * unit
        placed: list[tuple[int, SceneTile]] = []
        ring: SceneRing | None = None
        for row in range(RIVER_ROWS):
            first = row * RIVER_ROW_SIZE
            last = first + RIVER_ROW_SIZE if row < RIVER_ROWS - 1 else len(seat.river)
            cells = seat.river[first:last]
            if not cells:
                break
            t = (_CENTER_HALF + _STICK_GAP + row * _ROW_PITCH) * unit
            advance = [
                tile.height if cell.is_riichi_declaration else tile.width
                for cell in cells
            ]
            # 最終列は6枚を超えて伸びる。隣席の領域へ届く前に牌を重ねて詰める。
            limit = (_SEAT_EDGE + 2.6) * unit
            length = sum(advance)
            squeeze = 1.0
            if length > limit:
                squeeze = (limit - advance[-1]) / (length - advance[-1])
            s = start
            for cell, along in zip(cells, advance, strict=True):
                sideways = cell.is_riichi_declaration
                outward = tile.width if sideways else tile.height
                x, y, w, h = frame.rect(s, t, along, outward)
                variant: TileVariant = "normal"
                if cell.called_by is not None:
                    variant = "called"
                elif cell.is_tsumogiri:
                    variant = "tsumogiri"
                item = SceneTile(
                    cell.tile,
                    x,
                    y,
                    unit,
                    (frame.turns + sideways) % 4,
                    variant,
                    group=f"river:{seat.position}",
                )
                placed.append((y, item))
                if cell.is_latest and cell.called_by is None:
                    ring = SceneRing(
                        x - 1,
                        y - 1,
                        w + 2,
                        h + tile.depth + 2,
                        thickness=max(2, unit // 14),
                        group="latest",
                    )
                s += along * squeeze
        # 手前(画面の下)の牌を後から描き、奥の牌の厚みへ重ねる。
        placed.sort(key=lambda pair: pair[0])
        self.items.extend(item for _, item in placed)
        if ring is not None:
            self.items.append(ring)

    # -- 手牌と副露 ---------------------------------------------------------

    def _meld_cells(
        self, meld: GuiMeldView, seat: GuiSeatView, metrics: TileMetrics
    ) -> tuple[list[tuple[float, float, str | None, bool]], float]:
        """副露1組の`(s, 内側へのずれ, label, 横向きか)`と全長。

        鳴いた牌を横に倒し、その位置で誰から鳴いたかを示す
        (左端=上家、中=対面、右端=下家)。加槓で加えた牌は横の牌へ重ねる。どの
        牌を加えたか分からないときは、赤牌を元のポンの側へ置く。
        """
        tiles: list[str | None] = list(meld.tiles)
        if meld.from_seat is None or meld.called_tile is None:
            # 暗槓は両端を伏せる。
            # 赤牌は並び順の最後にあるので、内側へ移して見えるようにする。
            if len(tiles) == 4:
                tiles = [None, meld.tiles[0], meld.tiles[3], None]
            cells = [
                (index * metrics.width, 0.0, label, False)
                for index, label in enumerate(tiles)
            ]
            return cells, len(tiles) * metrics.width

        tiles.remove(meld.called_tile)
        added: str | None = None
        stacked = meld.type_label == KAKAN_LABEL
        if stacked:
            # 赤牌は並び順の最後にあるため、先頭は通常牌になる。
            added = tiles[0] if meld.added_tile is None else meld.added_tile
            tiles.remove(added)
        own = TABLE_POSITIONS.index(seat.position)
        source_position = self.names.get(meld.from_seat)
        if source_position is None:
            raise SceneError(f"unknown meld source: {meld.from_seat!r}")
        relative = (TABLE_POSITIONS.index(source_position) - own) % 4
        slot = {3: 0, 2: 1, 1: len(tiles)}.get(relative)
        if slot is None:
            raise SceneError("a meld cannot be called from its own seat")
        tiles.insert(slot, meld.called_tile)
        cells = []
        s = 0.0
        for index, label in enumerate(tiles):
            if index == slot:
                cells.append((s, 0.0, label, True))
                if stacked:
                    cells.append((s, float(metrics.width), added, True))
                s += metrics.height
            else:
                cells.append((s, 0.0, label, False))
                s += metrics.width
        return cells, s

    def _add_melds(
        self, seat: GuiSeatView, end: float, outer: float, width: int, limit: float
    ) -> float:
        """副露を席の右端`end`から内側へ並べ、使った左端のsを返す。

        `outer`は副露の外側の辺。最初の副露ほど右端(卓の角)へ置く。
        """
        if not seat.melds:
            return end
        frame = self.frame(seat.position)
        gap = 0.18 * width
        while True:
            metrics = tile_metrics(width)
            groups = [self._meld_cells(meld, seat, metrics) for meld in seat.melds]
            total = sum(length for _, length in groups) + gap * (len(groups) - 1)
            if total <= limit or width <= 8:
                break
            width -= 1
        placed: list[tuple[int, SceneTile]] = []
        cursor = end
        for cells, length in groups:
            origin = cursor - length
            for s, inward, label, sideways in cells:
                along = metrics.height if sideways else metrics.width
                outward = metrics.width if sideways else metrics.height
                t = outer - outward - inward
                x, y, _, _ = frame.rect(origin + s, t, along, outward)
                placed.append(
                    (
                        y,
                        SceneTile(
                            label,
                            x,
                            y,
                            width,
                            (frame.turns + sideways) % 4,
                            group=f"meld:{seat.position}",
                        ),
                    )
                )
            cursor = origin - gap
        placed.sort(key=lambda pair: pair[0])
        self.items.extend(item for _, item in placed)
        return cursor

    def add_far_hand(self, seat: GuiSeatView) -> None:
        """小さい手牌と副露。手牌が見える席だけを表向きに並べる。"""
        frame, u = self.frame(seat.position), self.u
        edge = _SEAT_EDGE * self.unit
        small = max(8, u(_SMALL_TILE))
        depth = tile_metrics(small).depth
        outer = edge - depth
        shows_hand = self.board.hand_position == seat.position
        concealed = max(0, FULL_HAND_TILES - 3 * len(seat.melds))
        width = max(8, u(_OPEN_HAND_TILE)) if shows_hand else small
        start = -FULL_HAND_TILES * width / 2
        used = concealed * width + (1.35 * width if shows_hand else 0)
        # 左席の副露は下へ伸びる。手前の手牌へ届かない位置で止める。
        end = edge
        if self.options.large_hand and seat.position == "left":
            end = (_RIVER_END + _ACTION_ROW - 0.4) * self.unit
        self._add_melds(seat, end, outer, small, end - (start + used) - 0.2 * small)

        group = f"hand:{seat.position}"
        if not shows_hand:
            across, _ = standing_size(small, 0)
            _, down = standing_size(small, 0)
            t = _HAND_START * self.unit + (_SEAT_BAND * self.unit - down) / 2
            standing: list[tuple[int, SceneItem]] = []
            for index in range(concealed):
                x, y, _, _ = frame.rect(start + index * small, t, across, down)
                standing.append(
                    (y, SceneStanding(x, y, small, frame.turns, group=group))
                )
            standing.sort(key=lambda pair: pair[0])
            self.items.extend(item for _, item in standing)
            return

        metrics = tile_metrics(width)
        t = edge - metrics.height - metrics.depth
        shown: list[tuple[int, SceneItem]] = []
        cells = [(index * width, label) for index, label in self._hand_cells()]
        for s, label in cells:
            x, y, _, _ = frame.rect(start + s, t, metrics.width, metrics.height)
            shown.append((y, SceneTile(label, x, y, width, frame.turns, group=group)))
        shown.sort(key=lambda pair: pair[0])
        self.items.extend(item for _, item in shown)

    def _hand_cells(self) -> list[tuple[float, str]]:
        """手牌の`(牌幅単位の位置, label)`。ツモ牌だけ少し離す。"""
        hand = self.board.hand_tiles
        cells = [(float(index), label) for index, label in enumerate(hand)]
        if self.board.drawn_tile is not None:
            cells.append((len(hand) + 0.35, self.board.drawn_tile))
        return cells

    def add_near_hand(
        self, seat: GuiSeatView, actions: Sequence[GuiActionView]
    ) -> None:
        """手前の大きい手牌。打牌の選択肢に対応する牌だけをclickできる。"""
        margin = self.u(0.4)
        available = self.width - 2 * margin
        width = min(
            round(self.unit * _HAND_WIDTH), int(available / (FULL_HAND_TILES + 1.45))
        )
        meld_width = max(8, round(width * 0.8))
        concealed = FULL_HAND_TILES - 3 * len(seat.melds)
        slots = max(concealed, len(self.board.hand_tiles)) + 1.75
        while seat.melds and width > 12:
            metrics = tile_metrics(meld_width)
            melds = sum(
                self._meld_cells(meld, seat, metrics)[1] + 0.18 * meld_width
                for meld in seat.melds
            )
            if slots * width + melds <= available:
                break
            width -= 1
            meld_width = max(8, round(width * 0.8))

        metrics = tile_metrics(width)
        span = (FULL_HAND_TILES + 1.35) * width
        left = round((self.width - span) / 2)
        top = self.height - self.u(_MARGIN) - metrics.height - metrics.depth
        top = min(
            top,
            self.center[1]
            + self.u(_RIVER_END + _ACTION_ROW + _HAND_LIFT)
            + self.hand_height
            - metrics.height
            - metrics.depth,
        )
        if seat.melds:
            meld = tile_metrics(meld_width)
            groups = [self._meld_cells(m, seat, meld)[1] for m in seat.melds]
            needed = sum(groups) + 0.18 * meld_width * (len(groups) - 1)
            hand_end = left + slots * width
            right = max(left + span, hand_end + needed)
            right = min(right, self.width - margin)
            # 副露が画面の右端で止まるときは、手牌の側を左へ寄せて空ける。
            left = min(left, int(right - needed - slots * width))
            outer = top + metrics.height + metrics.depth - meld.depth - self.center[1]
            self._add_melds(seat, right - self.center[0], outer, meld_width, needed + 1)

        choices = hand_choices(self.board, actions)
        selectable = any(action is not None for action in choices)
        for (offset, label), action in zip(self._hand_cells(), choices, strict=True):
            x = left + round(offset * width)
            y = top
            chosen = (
                action is not None
                and action.option_index == self.options.selected_option
            )
            if chosen:
                y -= self.u(_HAND_LIFT)
            variant: TileVariant = "normal"
            if selectable and action is None:
                variant = "disabled"
            option = None if action is None else action.option_index
            self.items.append(
                SceneTile(
                    label, x, y, width, 0, variant, group="hand", option_index=option
                )
            )
            if label.removesuffix("r") in self.board.dora_tiles or label.endswith("r"):
                dot = max(4, round(width * 0.16))
                self.items.append(
                    ScenePanel(
                        x + (width - dot) // 2,
                        y - dot - 2,
                        dot,
                        dot,
                        dot / 2,
                        _STRIP_ACTIVE,
                        _STRIP_ACTIVE,
                        group="hand-dora",
                    )
                )
            if option is not None:
                self.hits.append(
                    SceneHit(
                        x,
                        top - self.u(_HAND_LIFT),
                        width,
                        metrics.height + metrics.depth + self.u(_HAND_LIFT),
                        option_index=option,
                        group="hand",
                    )
                )

    # -- 操作 ---------------------------------------------------------------

    def action_band(self) -> tuple[int, int]:
        """操作行の`(上端, 高さ)`。手牌が小さい画面では卓の下端に置く。"""
        if not self.options.large_hand:
            top = self.center[1] + self.u(_SEAT_EDGE + _MARGIN)
            return top, self.u(_CAPTION_ROW)
        top = self.center[1] + self.u(_RIVER_END) + self.u(0.14)
        return top, self.u(_ACTION_ROW - 0.24)

    def add_prompt(self) -> None:
        if not self.options.prompt:
            return
        top, height = self.action_band()
        text = self.options.prompt
        size = fit_text_size(text, self.u(0.56), self.width * 0.9)
        width = text_width(text, size) + self.u(1.2)
        panel = round(size * 1.9)
        self.items.append(
            ScenePanel(
                (self.width - width) // 2,
                top + (height - panel) // 2,
                width,
                panel,
                panel / 2,
                CENTER_BOTTOM,
                CENTER_BOTTOM,
                opacity=0.62,
                group="prompt",
            )
        )
        self.items.append(
            SceneText(self.width // 2, top + height // 2, text, size, group="prompt")
        )

    def add_actions(self, actions: Sequence[GuiActionView]) -> None:
        if not actions:
            return
        top, height = self.action_band()
        keyed = action_keys(actions)
        specs = [_button_spec(action, key, height) for key, action in keyed]
        gap = self.u(0.24)
        # 左右の席の手牌・副露へ重ならない幅に収める。
        limit = min(self.width - self.u(0.8), 2 * self.u(_HAND_START - 0.1))
        rows = _wrap([spec.width for spec in specs], gap, limit)
        if len(rows) > 1:
            height = (height - gap * (len(rows) - 1) // 2) // len(rows)
            specs = [_button_spec(action, key, height) for key, action in keyed]
            rows = _wrap([spec.width for spec in specs], gap, limit)
        cursor = 0
        for row_index, count in enumerate(rows):
            row = specs[cursor : cursor + count]
            cursor += count
            total = sum(spec.width for spec in row) + gap * (len(row) - 1)
            x = (self.width - total) // 2
            y = top + row_index * (height + gap // 2)
            for spec in row:
                self._add_button(spec, x, y, height)
                x += spec.width + gap

    def _add_button(self, spec: "_ButtonSpec", x: int, y: int, height: int) -> None:
        action = spec.action
        selected = action.option_index == self.options.selected_option
        top, bottom, border, color = _BUTTON_COLORS[action.kind]
        self.items.append(
            ScenePanel(
                x,
                y,
                spec.width,
                height,
                height * 0.24,
                top,
                bottom,
                border=hex_color("#ffffff") if selected else border,
                group=f"action:{action.option_index}",
            )
        )
        cursor = x + spec.padding
        self.items.append(
            SceneText(
                cursor,
                y + height // 2,
                spec.title,
                spec.size,
                color=color,
                bold=True,
                anchor="w",
                group=f"action:{action.option_index}",
            )
        )
        cursor += text_width(spec.title, spec.size) + spec.padding // 2
        if action.tiles:
            metrics = tile_metrics(spec.tile_width)
            marked = False
            for label in action.tiles:
                called = not marked and label == action.called_tile
                marked = marked or called
                self.items.append(
                    SceneTile(
                        label,
                        cursor,
                        y + (height - metrics.height - metrics.depth) // 2,
                        spec.tile_width,
                        0,
                        "highlight" if called else "normal",
                        group=f"action:{action.option_index}",
                    )
                )
                cursor += spec.tile_width
        self.items.append(
            SceneText(
                x + spec.width - round(height * 0.12),
                y + round(height * 0.1),
                spec.key,
                max(7, round(height * 0.22)),
                color=color,
                anchor="ne",
                group=f"action:{action.option_index}",
            )
        )
        self.hits.append(
            SceneHit(
                x,
                y,
                spec.width,
                height,
                option_index=action.option_index,
                group="action",
            )
        )

    def add_announcements(self) -> None:
        for announcement in self.options.announcements:
            frame = self.frame(announcement.position)
            size = self.u(1.15)
            width = text_width(announcement.text, size) + self.u(1.3)
            height = round(size * 1.7)
            # 河の打牌を隠さないよう、伏せた手牌の側(手前は操作行)へ出す。
            depth = height if frame.turns % 2 == 0 else width
            band = self.u(_ACTION_ROW if frame.turns == 0 else _SEAT_BAND)
            x, y = frame.point(0, self.u(_RIVER_END) + max(depth, band) / 2)
            x = min(max(x, width // 2 + 2), self.width - width // 2 - 2)
            y = min(max(y, height // 2 + 2), self.height - height // 2 - 2)
            self.items.append(
                ScenePanel(
                    x - width // 2,
                    y - height // 2,
                    width,
                    height,
                    height / 2,
                    hex_color("#fff6dc"),
                    hex_color("#ffe2a0"),
                    border=hex_color("#c98a1e"),
                    group="announcement",
                )
            )
            self.items.append(
                SceneText(
                    x,
                    y,
                    announcement.text,
                    size,
                    color="#8c2f16",
                    bold=True,
                    group="announcement",
                )
            )


_BUTTON_COLORS: dict[ActionKind, tuple[Color, Color, Color, str]] = {
    "win": (
        hex_color("#f0604a"),
        hex_color("#c2332a"),
        hex_color("#ffb9a6"),
        "#ffffff",
    ),
    "riichi": (
        hex_color("#f7b645"),
        hex_color("#dd8d1f"),
        hex_color("#ffe2a8"),
        "#3a2204",
    ),
    "call": (
        hex_color("#3f8fc4"),
        hex_color("#27679a"),
        hex_color("#a9d8f5"),
        "#ffffff",
    ),
    "draw": (
        hex_color("#8f6fc0"),
        hex_color("#694b9c"),
        hex_color("#d6c3f3"),
        "#ffffff",
    ),
    "pass": (
        hex_color("#5c6b68"),
        hex_color("#424f4c"),
        hex_color("#9fb0ab"),
        "#ffffff",
    ),
    "discard": (
        hex_color("#4b8a68"),
        hex_color("#336a4d"),
        hex_color("#a8d9bf"),
        "#ffffff",
    ),
}


@dataclass(frozen=True)
class _ButtonSpec:
    action: GuiActionView
    title: str
    key: str
    size: int
    tile_width: int
    padding: int
    width: int


def action_keys(
    actions: Sequence[GuiActionView],
) -> tuple[tuple[str, GuiActionView], ...]:
    """buttonの並び順と、表示して実際に受け付けるkey。

    engineが渡した順を保ち、「何もしない」パスだけを常に右端へ置く。
    """
    active = [action for action in actions if action.style != "pass"]
    passes = [action for action in actions if action.style == "pass"]
    return tuple(
        (str(index), action) for index, action in enumerate(active, start=1)
    ) + tuple(("P", action) for action in passes)


def _button_spec(action: GuiActionView, key: str, height: int) -> _ButtonSpec:
    title = action.title or action.label
    size = max(8, round(height * 0.4))
    tile_width = max(6, round(height * 0.52))
    padding = round(height * 0.36)
    width = text_width(title, size) + 2 * padding
    if action.tiles:
        width += len(action.tiles) * tile_width + padding // 2
    width = max(width, round(height * 2.2))
    return _ButtonSpec(action, title, key, size, tile_width, padding, width)


def _wrap(widths: Sequence[int], gap: int, limit: int) -> list[int]:
    """横幅へ収まるように並べたときの、各行の個数。"""
    rows: list[int] = []
    count, used = 0, 0
    for width in widths:
        needed = width if count == 0 else used + gap + width
        if count and needed > limit:
            rows.append(count)
            count, used = 1, width
            continue
        count, used = count + 1, needed
    rows.append(count)
    return rows


def hand_choices(
    board: GuiBoardView, actions: Sequence[GuiActionView]
) -> tuple[GuiActionView | None, ...]:
    """手牌の並び順(最後がツモ牌)に対応する、打牌の選択肢。

    同じ種類の牌は1つの選択肢を共有する。ツモ牌はツモ切りだけに対応させ、
    選択肢を持たない牌はNoneとする。
    """
    discards = {
        action.tile_label: action
        for action in actions
        if action.style == "discard" and action.tile_label is not None
    }
    choices = [discards.get(label) for label in board.hand_tiles]
    if board.drawn_tile is not None:
        choices.append(
            next(
                (
                    action
                    for action in actions
                    if action.style == "tsumogiri"
                    and action.tile_label == board.drawn_tile
                ),
                None,
            )
        )
    return tuple(choices)


def choice_order(
    board: GuiBoardView, actions: Sequence[GuiActionView]
) -> tuple[int, ...]:
    """左右keyで移動する順番のoption index。手牌を左から、次に操作button。"""
    order: list[int] = []
    for action in (
        *hand_choices(board, actions),
        *(action for _, action in action_keys(panel_actions(actions))),
    ):
        if action is not None and action.option_index not in order:
            order.append(action.option_index)
    return tuple(order)


def panel_actions(actions: Sequence[GuiActionView]) -> tuple[GuiActionView, ...]:
    """手牌のclickでは選べず、操作行のbuttonとして出す選択肢。"""
    return tuple(
        action for action in actions if action.style not in ("discard", "tsumogiri")
    )


def build_table_scene(
    board: GuiBoardView,
    actions: Sequence[GuiActionView],
    *,
    width: int,
    height: int,
    options: SceneOptions | None = None,
) -> Scene:
    """盤面1枚分のsceneを組み立てる。"""
    if options is None:
        options = SceneOptions()
    builder = _SceneBuilder(board, width, height, options)
    by_position = {seat.position: seat for seat in board.seats}
    builder.add_center()
    for position in ("top", "left", "right", "bottom"):
        builder.add_river(by_position[position])
    for position in ("top", "left", "right"):
        builder.add_far_hand(by_position[position])
    if options.large_hand:
        buttons = panel_actions(actions)
        if buttons:
            builder.add_actions(buttons)
        else:
            builder.add_prompt()
        builder.add_near_hand(by_position["bottom"], actions)
    else:
        builder.add_far_hand(by_position["bottom"])
        builder.add_prompt()
    builder.add_announcements()
    return Scene(width, height, builder.unit, tuple(builder.items), tuple(builder.hits))
