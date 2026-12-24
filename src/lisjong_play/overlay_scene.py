"""卓の上へ重ねる画面(開始・局結果・半荘結果・操作説明)のlayout。

卓と同じ部品(`table_scene`)だけを使うTk非依存の計算で、点数・役・順位は
受け取った表示modelの値をそのまま置く。押せる場所は`SceneHit.command`で返し、
何をするかは画面側が決める。
"""

from collections.abc import Sequence
from dataclasses import dataclass

from lisjong_play.gui_result import (
    GuiMatchResultView,
    GuiRoundResultView,
    GuiScoreLine,
    GuiWinView,
)
from lisjong_play.table_scene import (
    ACCENT,
    CENTER_BORDER,
    TEXT_DARK,
    TEXT_LIGHT,
    TEXT_MUTED,
    Scene,
    SceneHit,
    SceneItem,
    ScenePanel,
    SceneText,
    SceneTile,
    TextAnchor,
    fit_text_size,
    text_width,
)
from lisjong_play.tile_art import Color, TileVariant, hex_color, tile_metrics

COMMAND_START = "start"
COMMAND_RANDOM_SEED = "random_seed"
COMMAND_OPPONENT = "opponent:"
COMMAND_CONTINUE = "continue"
COMMAND_SHOW_TABLE = "show_table"
COMMAND_WIN = "win:"
COMMAND_REPLAY_SEED = "replay_seed"
COMMAND_NEW_SEED = "new_seed"
COMMAND_MENU = "menu"
COMMAND_CLOSE_HELP = "close_help"

_SHADE = hex_color("#050d0a")
_CARD_TOP = hex_color("#1d3a32")
_CARD_BOTTOM = hex_color("#142a24")
_INSET = hex_color("#10231e")
_INSET_BRIGHT = hex_color("#2b5245")
_GOLD_TOP = hex_color("#f8cf62")
_GOLD_BOTTOM = hex_color("#dca22e")
_GOLD_BORDER = hex_color("#ffe9ae")
_PLAIN_TOP = hex_color("#3a6354")
_PLAIN_BOTTOM = hex_color("#294a3e")
GAIN = "#8fe3a8"
LOSS = "#ff9c8a"

HELP_LINES: tuple[tuple[str, str], ...] = (
    ("牌をクリック", "その牌を捨てる"),
    ("← → / Enter", "牌やボタンを選ぶ / 決定する"),
    ("1 〜 9", "番号つきのボタンを押す"),
    ("P", "パスする"),
    ("Space / 卓をクリック", "AIの手番の演出を先へ進める"),
    ("中央の点数へカーソル", "自分との点差を表示する"),
    ("L", "記録欄の表示を切り替える"),
    ("F11", "全画面表示を切り替える"),
    ("F1", "この説明を開く"),
)


@dataclass(frozen=True)
class OpponentCard:
    key: str
    title: str
    description: tuple[str, ...]


class _Card:
    """中央のカード1枚。長さはすべてem(基準文字の大きさ)で指定する。"""

    def __init__(self, width: int, height: int, *, columns: float, rows: float):
        self.width = width
        self.height = height
        self.em = max(7, min(24, int(min(width / (columns + 2), height / (rows + 1)))))
        self.columns = columns
        self.rows = rows
        self.left = (width - round(columns * self.em)) // 2
        self.top = max(0, (height - round(rows * self.em)) // 2)
        self.items: list[SceneItem] = [
            ScenePanel(0, 0, width, height, 0, _SHADE, _SHADE, opacity=0.62)
        ]
        self.hits: list[SceneHit] = []
        self.panel(0, 0, columns, rows, _CARD_TOP, _CARD_BOTTOM, CENTER_BORDER, 0.9)

    def x(self, value: float) -> int:
        return self.left + round(value * self.em)

    def y(self, value: float) -> int:
        return self.top + round(value * self.em)

    def panel(
        self,
        x: float,
        y: float,
        width: float,
        height: float,
        top: Color,
        bottom: Color,
        border: Color | None = None,
        radius: float = 0.45,
        group: str = "card",
    ) -> None:
        self.items.append(
            ScenePanel(
                self.x(x),
                self.y(y),
                round(width * self.em),
                round(height * self.em),
                radius * self.em,
                top,
                bottom,
                border=border,
                group=group,
            )
        )

    def text(
        self,
        x: float,
        y: float,
        text: str,
        size: float = 1.0,
        *,
        color: str = TEXT_LIGHT,
        bold: bool = False,
        anchor: TextAnchor = "w",
        width: float | None = None,
        group: str = "text",
    ) -> int:
        """描いた幅(px)を返す。`width`を渡すと収まる大きさへ縮める。"""
        pixels = max(7, round(size * self.em))
        if width is not None:
            pixels = fit_text_size(text, pixels, width * self.em)
        self.items.append(
            SceneText(
                self.x(x),
                self.y(y),
                text,
                pixels,
                color=color,
                bold=bold,
                anchor=anchor,
                group=group,
            )
        )
        return text_width(text, pixels)

    def tiles(
        self,
        left: int,
        top: int,
        labels: Sequence[str],
        width: int,
        *,
        variant: TileVariant = "normal",
        group: str = "tiles",
    ) -> int:
        """牌を1列に並べ、次に使えるxを返す。座標はpx。"""
        for index, label in enumerate(labels):
            self.items.append(
                SceneTile(label, left + index * width, top, width, 0, variant, group)
            )
        return left + len(labels) * width

    def button(
        self,
        x: float,
        y: float,
        width: float,
        height: float,
        text: str,
        command: str,
        *,
        primary: bool = False,
    ) -> None:
        colors = (
            (_GOLD_TOP, _GOLD_BOTTOM, _GOLD_BORDER)
            if primary
            else (_PLAIN_TOP, _PLAIN_BOTTOM, CENTER_BORDER)
        )
        self.panel(x, y, width, height, *colors, group=f"button:{command}")
        self.text(
            x + width / 2,
            y + height / 2,
            text,
            1.05,
            color=TEXT_DARK if primary else TEXT_LIGHT,
            bold=True,
            anchor="center",
            width=width - 0.8,
            group=f"button:{command}",
        )
        self.hit(x, y, width, height, command)

    def hit(
        self, x: float, y: float, width: float, height: float, command: str
    ) -> None:
        self.hits.append(
            SceneHit(
                self.x(x),
                self.y(y),
                round(width * self.em),
                round(height * self.em),
                command=command,
                group="command",
            )
        )

    def buttons(self, y: float, entries: Sequence[tuple[str, str]]) -> None:
        """下端の操作。先頭を主操作として右端へ置き、Enterと対応させる。"""
        width, gap = 11.0, 0.8
        x = self.columns - 1.4 - width
        for index, (text, command) in enumerate(entries):
            self.button(x, y, width, 2.5, text, command, primary=index == 0)
            x -= width + gap

    def scene(self) -> Scene:
        return Scene(
            self.width, self.height, self.em, tuple(self.items), tuple(self.hits)
        )


def _signed(value: int) -> str:
    return "±0" if value == 0 else f"{value:+,}"


def _delta_color(value: int) -> str:
    if value == 0:
        return TEXT_MUTED
    return GAIN if value > 0 else LOSS


def _add_scores(card: _Card, y: float, scores: Sequence[GuiScoreLine]) -> None:
    gap = 0.5
    width = (card.columns - 2.8 - gap * (len(scores) - 1)) / len(scores)
    for index, line in enumerate(scores):
        x = 1.4 + index * (width + gap)
        fill = _INSET_BRIGHT if line.delta > 0 else _INSET
        card.panel(x, y, width, 4.9, fill, _INSET, group="score")
        card.text(x + 0.6, y + 0.95, line.label, 0.85, color=TEXT_MUTED, width=6)
        if line.note:
            card.text(
                x + width - 0.6,
                y + 0.95,
                line.note,
                0.85,
                color=ACCENT,
                bold=True,
                anchor="e",
                width=width - 7,
            )
        card.text(
            x + width - 0.6,
            y + 2.5,
            f"{line.after:,}",
            1.5,
            bold=True,
            anchor="e",
        )
        card.text(x + 0.6, y + 4.1, f"{line.before:,}", 0.85, color=TEXT_MUTED)
        card.text(
            x + width - 0.6,
            y + 4.1,
            _signed(line.delta),
            1.0,
            color=_delta_color(line.delta),
            bold=True,
            anchor="e",
        )


def _add_win_hand(card: _Card, y: float, win: GuiWinView) -> None:
    """手牌・副露・和了牌を1列に並べる。入りきらない副露は牌を縮めて収める。"""
    assert win.winning_tile is not None
    slots = len(win.hand_tiles) + 1 + sum(len(meld.tiles) for meld in win.melds)
    gaps = 0.7 + 0.5 * len(win.melds)
    available = (card.columns - 2.8) * card.em
    width = max(8, min(round(2.05 * card.em), int(available / (slots + gaps))))
    metrics = tile_metrics(width)
    left = card.x(1.4)
    top = card.y(y) + (round(3.1 * card.em) - metrics.height - metrics.depth) // 2
    left = card.tiles(left, top, win.hand_tiles, width, group="win-hand")
    left += round(0.35 * width)
    left = card.tiles(
        left, top, (win.winning_tile,), width, variant="highlight", group="win-tile"
    )
    for meld in win.melds:
        left += round(0.5 * width)
        left = card.tiles(left, top, meld.tiles, width, group="win-meld")


def _add_indicators(card: _Card, y: float, result: GuiRoundResultView) -> None:
    width = max(8, round(1.35 * card.em))
    metrics = tile_metrics(width)
    left = card.x(1.4)
    top = card.y(y) - (metrics.height + metrics.depth) // 2
    for title, labels in (
        ("ドラ表示牌", result.dora_indicators),
        ("裏ドラ表示牌", result.ura_indicators),
    ):
        if not labels:
            continue
        size = max(7, round(0.85 * card.em))
        card.items.append(
            SceneText(left, card.y(y), title, size, color=TEXT_MUTED, anchor="w")
        )
        left += text_width(title, size) + round(0.5 * card.em)
        left = card.tiles(left, top, labels, width, group="indicator")
        left += round(1.4 * card.em)


def build_round_result_scene(
    result: GuiRoundResultView, width: int, height: int, *, win_index: int = 0
) -> Scene:
    """局結果。和了者が複数いるときは1人ずつ切り替えて見せる。"""
    win = result.wins[win_index] if result.wins else None
    detailed = win is not None and win.winning_tile is not None
    yaku_rows = 0
    if detailed:
        assert win is not None
        yaku_rows = (len(win.yaku) + 1) // 2
    body = 0.0
    if detailed:
        body = 3.6 + 2.4 + 0.6 + yaku_rows * 1.55 + 0.4 + 2.6
    rows = 4.6 + body + 5.9 + 3.6
    card = _Card(width, height, columns=44, rows=rows)

    card.text(1.4, 1.5, result.title, 1.05, color=TEXT_MUTED)
    headline = result.headline
    if win is not None:
        headline = f"{win.method}  {win.label}"
    used = card.text(1.4, 3.3, headline, 1.9, color=ACCENT, bold=True, width=26)
    card.items.append(
        SceneText(
            card.x(1.4) + used + card.em,
            card.y(3.45),
            result.detail,
            max(7, round(1.05 * card.em)),
            color=TEXT_LIGHT,
            anchor="w",
        )
    )
    if len(result.wins) > 1:
        for index, candidate in enumerate(result.wins):
            card.button(
                card.columns - 1.4 - 4.4 * (len(result.wins) - index),
                0.7,
                4.0,
                1.9,
                candidate.name,
                f"{COMMAND_WIN}{index}",
                primary=index == win_index,
            )

    y = 4.6
    if detailed:
        assert win is not None
        _add_win_hand(card, y, win)
        y += 3.6
        _add_indicators(card, y + 1.1, result)
        y += 2.4
        card.panel(1.4, y, 41.2, 0.6 + yaku_rows * 1.55, _INSET, _INSET)
        for index, (name, value) in enumerate(win.yaku):
            column, row = divmod(index, yaku_rows)
            x = 2.2 + column * 20.4
            line = y + 0.3 + (row + 0.5) * 1.55
            card.text(x, line, name, 1.0, width=14)
            card.text(x + 18.6, line, value, 1.0, color=ACCENT, anchor="e")
        y += 1.0 + yaku_rows * 1.55
        summary = "  ".join(part for part in (win.value, win.limit) if part)
        if win.other_interpretations:
            summary += f"  (同点の解釈 ほか{win.other_interpretations}通り)"
        card.text(1.6, y + 1.2, summary, 1.15, width=24)
        card.text(
            card.columns - 1.6,
            y + 1.2,
            win.points,
            1.9,
            color=ACCENT,
            bold=True,
            anchor="e",
            width=17,
        )
        y += 2.6
    _add_scores(card, y, result.scores)
    y += 5.9
    card.buttons(
        y - 0.1,
        (
            ("次の局へ" if result.has_next_round else "最終結果へ", COMMAND_CONTINUE),
            ("卓を見る", COMMAND_SHOW_TABLE),
        ),
    )
    return card.scene()


def build_match_result_scene(
    result: GuiMatchResultView, width: int, height: int, *, own_name: str
) -> Scene:
    card = _Card(width, height, columns=38, rows=6.0 + 4 * 3.4 + 3.6)
    card.text(1.4, 1.7, "半荘終了", 1.0, color=TEXT_MUTED)
    own = next((line for line in result.ranks if line.name == own_name), None)
    title = "最終結果" if own is None else f"あなたは {own.rank}位"
    card.text(1.4, 3.7, title, 2.1, color=ACCENT, bold=True)
    card.text(36.6, 3.9, result.reason, 1.05, anchor="e", color=TEXT_MUTED)
    for index, line in enumerate(result.ranks):
        y = 5.6 + index * 3.4
        is_own = line.name == own_name
        fill = _INSET_BRIGHT if is_own else _INSET
        card.panel(
            1.4,
            y,
            35.2,
            3.0,
            fill,
            _INSET,
            _GOLD_BOTTOM if is_own else None,
            group="rank",
        )
        color = ACCENT if line.rank == 1 else TEXT_LIGHT
        card.text(2.4, y + 1.5, f"{line.rank}位", 1.5, color=color, bold=True)
        name = f"{line.name}（あなた）" if is_own else line.name
        card.text(8.0, y + 1.5, name, 1.2, width=11)
        card.text(
            26.4, y + 1.5, f"{line.points:,}点", 1.4, bold=True, anchor="e", width=9
        )
        value = float(line.final_points)
        card.text(
            35.6,
            y + 1.5,
            line.final_points,
            1.3,
            color=GAIN if value > 0 else LOSS if value < 0 else TEXT_MUTED,
            bold=True,
            anchor="e",
        )
    card.buttons(
        6.0 + 4 * 3.4 + 0.3,
        (
            ("新しい半荘", COMMAND_NEW_SEED),
            ("同じ牌山で再戦", COMMAND_REPLAY_SEED),
            ("設定へ戻る", COMMAND_MENU),
        ),
    )
    return card.scene()


def seed_field_rect(width: int, height: int) -> tuple[int, int, int, int]:
    """開始画面で、seedの入力欄を重ねる`(x, y, width, height)`。"""
    card = _start_card(width, height)
    return (card.x(8.6), card.y(18.1), round(12 * card.em), round(2.2 * card.em))


def _start_card(width: int, height: int) -> _Card:
    return _Card(width, height, columns=46, rows=26)


def build_start_scene(
    cards: Sequence[OpponentCard],
    selected: str,
    width: int,
    height: int,
) -> Scene:
    card = _start_card(width, height)
    card.text(1.8, 2.5, "lisjong-play", 2.0, color=ACCENT, bold=True)
    card.text(
        1.8, 4.7, "あなた（P1）と AI 3人で、半荘を1回打ちます", 1.05, color=TEXT_MUTED
    )
    card.text(1.8, 6.9, "対戦相手", 1.05, bold=True)
    gap = 0.8
    span = (card.columns - 3.6 - gap * (len(cards) - 1)) / len(cards)
    for index, entry in enumerate(cards):
        x = 1.8 + index * (span + gap)
        chosen = entry.key == selected
        command = f"{COMMAND_OPPONENT}{entry.key}"
        card.panel(
            x,
            8.0,
            span,
            8.4,
            _INSET_BRIGHT if chosen else _INSET,
            _INSET,
            _GOLD_TOP if chosen else CENTER_BORDER,
            group=f"button:{command}",
        )
        card.text(
            x + 0.9,
            9.6,
            entry.title,
            1.25,
            color=ACCENT if chosen else TEXT_LIGHT,
            bold=True,
            width=span - 1.8,
        )
        for row, text in enumerate(entry.description):
            card.text(
                x + 0.9,
                11.6 + row * 1.5,
                text,
                0.9,
                color=TEXT_LIGHT if chosen else TEXT_MUTED,
                width=span - 1.8,
            )
        card.hit(x, 8.0, span, 8.4, command)
    card.text(1.8, 19.2, "牌山 (seed)", 1.05, bold=True)
    card.button(21.4, 18.1, 8.5, 2.2, "ランダム", COMMAND_RANDOM_SEED)
    card.text(
        1.8,
        21.6,
        "同じ seed と相手なら、同じ配牌・牌山になります",
        0.85,
        color=TEXT_MUTED,
    )
    card.button(31.2, 18.1, 13.0, 3.6, "対局開始", COMMAND_START, primary=True)
    card.text(
        1.8,
        24.2,
        "Enter 開始    ← → 相手を選ぶ    F1 操作説明    F11 全画面",
        0.85,
        color=TEXT_MUTED,
    )
    return card.scene()


def build_help_scene(legend: str, width: int, height: int) -> Scene:
    legends = legend.split(" / ")
    rows = 4.6 + len(HELP_LINES) * 1.75 + 2.4 + ((len(legends) + 1) // 2) * 1.6 + 3.4
    card = _Card(width, height, columns=40, rows=rows)
    card.text(1.8, 2.3, "操作説明", 1.7, color=ACCENT, bold=True)
    y = 4.6
    for keys, description in HELP_LINES:
        card.text(1.8, y, keys, 1.0, bold=True, width=13)
        card.text(15.4, y, description, 1.0, color=TEXT_MUTED, width=23)
        y += 1.75
    y += 0.6
    card.text(1.8, y, "牌の見かた", 1.05, color=ACCENT, bold=True)
    y += 1.7
    for index, text in enumerate(legends):
        row, column = divmod(index, 2)
        card.text(1.8 + column * 18.6, y + row * 1.6, text, 0.95, width=17.6)
    card.buttons(card.rows - 3.1, (("閉じる", COMMAND_CLOSE_HELP),))
    return card.scene()
