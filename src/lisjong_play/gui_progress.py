"""engineが順序付きで届けるprogress factを、表示中の卓へ1件ずつ反映する。

AIの打牌や鳴きを1手ずつ見せるための、表示専用の途中経過である。snapshotの
差分から過去の行動を推測せず、`lisjong_engine`がdeliveryした事実だけを使う。
次に届く`SeatObservation`由来の盤面が常に正であり、GUIは受け取った時点で
途中経過を捨てて置き換える。点数・残り山・合法手はここでは変えない。
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Literal

from lisjong_engine.public_state import PublicMeldType
from lisjong_engine.round_progress import (
    DiscardProgress,
    DoraIndicatorRevealedProgress,
    KanConfirmedProgress,
    KanDeclaredProgress,
    MeldCalledProgress,
    RiichiDeclaredProgress,
    RiichiEstablishedProgress,
    RiichiFailedProgress,
    RoundProgressFact,
)

from lisjong_play.formatting import format_meld_type, format_seat, format_tile
from lisjong_play.gui_model import (
    KAKAN_LABEL,
    RIICHI_ESTABLISHED_LABEL,
    RIICHI_PENDING_LABEL,
    AddedTileNotes,
    GuiBoardView,
    GuiMeldView,
    GuiRiverTile,
    GuiSeatView,
    TablePosition,
    build_gui_meld_view,
)
from lisjong_play.renderer import UnsupportedDeliveryItemError

ProgressKind = Literal[
    "discard",
    "call",
    "kan_declared",
    "kan_confirmed",
    "riichi_declared",
    "riichi_established",
    "riichi_failed",
    "dora",
]

_PON_LABEL = format_meld_type(PublicMeldType.PON)
_ANNOUNCEMENTS = {"daiminkan": "カン", "ankan": "カン", "kakan": "カン"}
_SUIT_ORDER = {"m": 0, "p": 1, "s": 2}
_HONOR_ORDER = "東南西北白發中"


class GuiProgressError(ValueError):
    """progress factを表示中の卓へ一意に反映できない場合。"""


@dataclass(frozen=True)
class GuiProgress:
    """1件のprogress factの表示用snapshot。"""

    kind: ProgressKind
    seat: str
    tile: str | None = None
    is_tsumogiri: bool = False
    meld: GuiMeldView | None = None
    announcement: str = ""


def build_gui_progress(fact: RoundProgressFact) -> GuiProgress:
    """progress factを表示用の値へ変換する。未知の型はfail closeする。"""
    if isinstance(fact, DoraIndicatorRevealedProgress):
        return GuiProgress(
            "dora", format_seat(fact.seat), tile=format_tile(fact.indicator)
        )
    if isinstance(fact, DiscardProgress):
        return GuiProgress(
            "discard",
            format_seat(fact.seat),
            tile=format_tile(fact.tile),
            is_tsumogiri=fact.is_tsumogiri,
        )
    if isinstance(fact, RiichiDeclaredProgress):
        return GuiProgress(
            "riichi_declared",
            format_seat(fact.seat),
            tile=format_tile(fact.tile),
            announcement="リーチ",
        )
    if isinstance(fact, RiichiEstablishedProgress):
        return GuiProgress("riichi_established", format_seat(fact.seat))
    if isinstance(fact, RiichiFailedProgress):
        return GuiProgress("riichi_failed", format_seat(fact.seat))
    for fact_type, kind, announces in (
        (MeldCalledProgress, "call", True),
        (KanDeclaredProgress, "kan_declared", True),
        (KanConfirmedProgress, "kan_confirmed", False),
    ):
        if isinstance(fact, fact_type):
            title = format_meld_type(fact.meld.meld_type)
            text = _ANNOUNCEMENTS.get(fact.meld.meld_type.value, title)
            return GuiProgress(
                kind,
                format_seat(fact.seat),
                meld=build_gui_meld_view(fact.meld),
                announcement=text if announces else "",
            )
    raise UnsupportedDeliveryItemError(
        f"unsupported RoundProgressFact type: {type(fact).__name__}"
    )


def tile_label_key(label: str) -> tuple[int, int, bool]:
    """手牌の表示順(萬子 -> 筒子 -> 索子 -> 字牌、赤は通常牌の後)。"""
    if label in _HONOR_ORDER:
        return (3, _HONOR_ORDER.index(label), False)
    return (_SUIT_ORDER[label[1]], int(label[0]), label.endswith("r"))


def seat_position(board: GuiBoardView, name: str) -> TablePosition:
    return _seat(board, name).position


def _seat(board: GuiBoardView, name: str) -> GuiSeatView:
    for seat in board.seats:
        if seat.name == name:
            return seat
    raise GuiProgressError(f"unknown seat: {name!r}")


def _with_seat(board: GuiBoardView, updated: GuiSeatView) -> GuiBoardView:
    return replace(
        board,
        seats=tuple(
            updated if seat.name == updated.name else seat for seat in board.seats
        ),
    )


def _without_latest(board: GuiBoardView) -> GuiBoardView:
    return replace(
        board,
        seats=tuple(
            replace(seat, river=tuple(replace(c, is_latest=False) for c in seat.river))
            for seat in board.seats
        ),
    )


def _take_from_hand(board: GuiBoardView, labels: Counter[str]) -> GuiBoardView:
    """手牌から指定の牌を抜き、残りのツモ牌を手牌へ収める。"""
    held = list(board.hand_tiles)
    if board.drawn_tile is not None:
        held.append(board.drawn_tile)
    for label in labels.elements():
        if label not in held:
            raise GuiProgressError(f"tile is not in the displayed hand: {label}")
        held.remove(label)
    return replace(
        board, hand_tiles=tuple(sorted(held, key=tile_label_key)), drawn_tile=None
    )


def _apply_discard(board: GuiBoardView, progress: GuiProgress) -> GuiBoardView:
    assert progress.tile is not None
    board = _without_latest(board)
    seat = _seat(board, progress.seat)
    cell = GuiRiverTile(progress.tile, progress.is_tsumogiri, False, None, True)
    if seat.position == board.hand_position:
        board = _take_from_hand(board, Counter([progress.tile]))
    return _with_seat(board, replace(seat, river=(*seat.river, cell)))


def _apply_call(board: GuiBoardView, progress: GuiProgress) -> GuiBoardView:
    meld = progress.meld
    assert meld is not None
    if meld.from_seat is None or meld.called_tile is None:
        raise GuiProgressError("a called meld requires its source")
    source = _seat(board, meld.from_seat)
    if not source.river or source.river[-1].tile != meld.called_tile:
        raise GuiProgressError("the called tile is not the latest discard")
    taken = replace(source.river[-1], called_by=progress.seat)
    board = _with_seat(board, replace(source, river=(*source.river[:-1], taken)))
    seat = _seat(board, progress.seat)
    if seat.position == board.hand_position:
        used = Counter(meld.tiles)
        used.subtract([meld.called_tile])
        board = _take_from_hand(board, used)
    return _with_seat(board, replace(seat, melds=(*seat.melds, meld)))


def _apply_kan(board: GuiBoardView, progress: GuiProgress) -> GuiBoardView:
    """暗槓は副露へ加え、加槓は元のポンを置き換える。"""
    meld = progress.meld
    assert meld is not None
    seat = _seat(board, progress.seat)
    melds = list(seat.melds)
    used = Counter(meld.tiles)
    if meld.type_label == KAKAN_LABEL:
        for index, existing in enumerate(melds):
            if existing.type_label == _PON_LABEL and not Counter(
                existing.tiles
            ) - Counter(meld.tiles):
                used.subtract(existing.tiles)
                melds[index] = meld
                break
        else:
            raise GuiProgressError("kakan has no matching pon")
    else:
        melds.append(meld)
    if seat.position == board.hand_position:
        board = _take_from_hand(board, used)
    return _with_seat(board, replace(seat, melds=tuple(melds)))


def apply_gui_progress(board: GuiBoardView, progress: GuiProgress) -> GuiBoardView:
    """表示中の卓へprogressを1件反映した、新しい卓を返す。"""
    if progress.kind == "discard":
        return _apply_discard(board, progress)
    if progress.kind == "call":
        return _apply_call(board, progress)
    if progress.kind == "kan_confirmed":
        return _apply_kan(board, progress)
    if progress.kind == "kan_declared":
        # 槍槓の反応が終わるまで副露は確定しない。声だけを出す。
        return board
    if progress.kind == "dora":
        assert progress.tile is not None
        return replace(board, dora_indicators=(*board.dora_indicators, progress.tile))
    seat = _seat(board, progress.seat)
    if progress.kind == "riichi_declared":
        if not seat.river or seat.river[-1].tile != progress.tile:
            raise GuiProgressError("the riichi tile is not the latest discard")
        declared = replace(seat.river[-1], is_riichi_declaration=True)
        seat = replace(
            seat, river=(*seat.river[:-1], declared), riichi=RIICHI_PENDING_LABEL
        )
    elif progress.kind == "riichi_established":
        seat = replace(seat, riichi=RIICHI_ESTABLISHED_LABEL)
    else:
        seat = replace(seat, riichi="")
    return _with_seat(board, seat)


class AddedTileTracker:
    """ポンと加槓の通知を順に受け取り、加えた牌を`AddedTileNotes`へ記す。"""

    def __init__(self) -> None:
        self._notes = AddedTileNotes()
        self._pons: dict[tuple[str, str], Counter[str]] = {}

    def clear(self) -> None:
        self._notes.clear()
        self._pons.clear()

    def observe(self, progress: GuiProgress) -> None:
        meld = progress.meld
        if meld is None or meld.called_tile is None:
            return
        key = (progress.seat, meld.called_tile.removesuffix("r"))
        if progress.kind == "call" and meld.type_label == _PON_LABEL:
            self._pons[key] = Counter(meld.tiles)
        elif progress.kind == "kan_confirmed" and key in self._pons:
            added = list((Counter(meld.tiles) - self._pons[key]).elements())
            if len(added) == 1:
                self._notes.note(progress.seat, added[0])

    def annotate(self, board: GuiBoardView) -> GuiBoardView:
        return self._notes.annotate(board)


def _public_facts(board: GuiBoardView) -> tuple[object, ...]:
    return (
        board.hand_tiles,
        board.dora_indicators,
        *((seat.name, seat.river, seat.melds, seat.riichi) for seat in board.seats),
    )


def build_opening_board(
    board: GuiBoardView, facts: Sequence[GuiProgress]
) -> GuiBoardView | None:
    """局の最初の正規盤面から、`facts`が起きる前の卓を作る。

    最初の盤面より前に自分は行動していないため、手牌は配牌のままである。
    `facts`を順に反映して正規盤面の公開情報へ戻ることを確かめ、戻らなければ
    推測で補わずNoneを返す。残り山は途中の枚数が分からないので示さない。点数と
    供託は、ほかの途中経過と同じく正規盤面の値のまま変えない。
    """
    revealed = sum(fact.kind == "dora" for fact in facts)
    known = len(board.dora_indicators) - revealed
    if known < 0:
        return None
    opening = replace(
        board,
        seats=tuple(
            replace(seat, river=(), melds=(), riichi="") for seat in board.seats
        ),
        drawn_tile=None,
        dora_indicators=board.dora_indicators[:known],
        dora_tiles=board.dora_tiles[:known],
        live_wall_remaining=None,
        active_position=None,
    )
    shown = opening
    try:
        for fact in facts:
            shown = apply_gui_progress(shown, fact)
    except GuiProgressError:
        return None
    return opening if _public_facts(shown) == _public_facts(board) else None
