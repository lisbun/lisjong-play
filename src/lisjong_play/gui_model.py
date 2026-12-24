"""Player-safe engine valuesからTk非依存のGUI表示modelを構築する。"""

from dataclasses import dataclass, replace
from typing import Literal

from lisjong_engine.action_descriptor import (
    ActionDescriptor,
    AnkanActionDescriptor,
    ChiActionDescriptor,
    DaiminkanActionDescriptor,
    DiscardActionDescriptor,
    KakanActionDescriptor,
    NineTerminalsActionDescriptor,
    PassActionDescriptor,
    PonActionDescriptor,
    RiichiActionDescriptor,
    RonActionDescriptor,
    TsumoActionDescriptor,
    is_action_descriptor,
)
from lisjong_engine.dora import dora_tile_type
from lisjong_engine.observation import ObservationDecisionKind, SeatObservation
from lisjong_engine.public_state import (
    PublicDiscard,
    PublicMeld,
    PublicMeldType,
    PublicRiichiStatus,
    PublicTile,
)
from lisjong_engine.seat import Seat

from lisjong_play.formatting import (
    UnsupportedActionDescriptorError,
    format_action_descriptor,
    format_meld_type,
    format_seat,
    format_tile,
    format_wind,
    tile_sort_key,
)
from lisjong_play.seat_display import (
    SEAT_ORDER,
    fixed_seat_name,
    round_seat_label,
    seat_wind_label,
)

TablePosition = Literal["bottom", "right", "top", "left"]
ActionStyle = Literal["discard", "tsumogiri", "pass", "action"]
# 操作buttonの色分けと文言だけに使う種別。合法性や優先順位は表さない。
ActionKind = Literal["discard", "call", "riichi", "win", "draw", "pass"]

#: 手前から反時計回り。席の並び順(P1 -> P2 -> P3 -> P4)と一致する。
TABLE_POSITIONS: tuple[TablePosition, ...] = ("bottom", "right", "top", "left")
_DECISION_LABELS = {
    ObservationDecisionKind.TURN: "自摸番",
    ObservationDecisionKind.RIICHI_DISCARD: "立直宣言牌選択",
    ObservationDecisionKind.DISCARD_REACTION: "打牌への反応",
    ObservationDecisionKind.KAKAN_REACTION: "加槓への反応",
    ObservationDecisionKind.ANKAN_REACTION: "暗槓への反応",
}
KAKAN_LABEL = format_meld_type(PublicMeldType.KAKAN)
RIICHI_PENDING_LABEL = "宣言中"
RIICHI_ESTABLISHED_LABEL = "立直"
_RIICHI_LABELS = {
    PublicRiichiStatus.NONE: "",
    PublicRiichiStatus.PENDING: RIICHI_PENDING_LABEL,
    PublicRiichiStatus.ESTABLISHED: RIICHI_ESTABLISHED_LABEL,
}


class GuiProjectionError(ValueError):
    """player-safe inputを一意なGUI表示へ投影できない場合。"""


@dataclass(frozen=True)
class GuiRiverTile:
    """河上の1枚分のpublic discard表示。

    tile画像とtsumogiri / riichi宣言 / 鳴かれた牌のmarkerをGUI側で文字列から
    逆parseしなくて済むよう、構造化したまま保持する。
    """

    tile: str
    is_tsumogiri: bool
    is_riichi_declaration: bool
    called_by: str | None
    is_latest: bool = False


@dataclass(frozen=True)
class GuiMeldView:
    """1件のpublic meld表示。

    `added_tile`は加槓で加えた牌。副露そのものには含まれない情報なので、
    順番に届いた事実から分かるときだけ`AddedTileNotes`が書き添える。
    """

    type_label: str
    tiles: tuple[str, ...]
    from_seat: str | None
    called_tile: str | None
    added_tile: str | None = None


@dataclass(frozen=True)
class GuiSeatView:
    """卓上の1席分のpublic表示。"""

    position: TablePosition
    label: str
    score: int
    riichi: str
    melds: tuple[GuiMeldView, ...]
    river: tuple[GuiRiverTile, ...]
    name: str = ""
    wind: str = ""
    is_dealer: bool = False


@dataclass(frozen=True)
class GuiBoardView:
    """1回のdecisionで表示するviewer-relative卓。

    `round_label` / `center_detail`は1行のtext表示用、`round_name`以降は卓の
    中央情報を部品ごとに描くための同じ事実である。`hand_position`は、この
    boardが持つ手牌の持ち主が座る位置を表す。
    """

    round_label: str
    decision_label: str
    center_detail: str
    dora_indicators: tuple[str, ...]
    seats: tuple[GuiSeatView, ...]
    hand_tiles: tuple[str, ...]
    drawn_tile: str | None
    round_name: str = ""
    honba: int = 0
    riichi_sticks: int = 0
    live_wall_remaining: int | None = None
    hand_position: TablePosition = "bottom"
    active_position: TablePosition | None = None
    dora_tiles: tuple[str, ...] = ()


@dataclass(frozen=True)
class GuiActionView:
    """original option indexへ対応するGUI button表示。

    `title` / `tiles` / `called_tile`は牌画像つきbuttonのための構造化表示で、
    `label`と同じdescriptorから作る。`tiles`は操作後に晒す牌の組である。
    """

    option_index: int
    label: str
    style: ActionStyle
    tile_label: str | None
    kind: ActionKind = "discard"
    title: str = ""
    tiles: tuple[str, ...] = ()
    called_tile: str | None = None


def _river_tile(discard: PublicDiscard, *, latest_order: int) -> GuiRiverTile:
    return GuiRiverTile(
        tile=format_tile(discard.tile),
        is_tsumogiri=discard.is_tsumogiri,
        is_riichi_declaration=discard.is_riichi_declaration,
        called_by=(
            format_seat(discard.called_by) if discard.called_by is not None else None
        ),
        is_latest=discard.order == latest_order,
    )


def build_gui_meld_view(meld: PublicMeld) -> GuiMeldView:
    """engineのpublic meldを表示用の値へ変換する。"""
    return GuiMeldView(
        type_label=format_meld_type(meld.meld_type),
        tiles=tuple(
            format_tile(tile) for tile in sorted(meld.tiles, key=tile_sort_key)
        ),
        from_seat=(format_seat(meld.from_seat) if meld.from_seat is not None else None),
        called_tile=(
            format_tile(meld.called_tile) if meld.called_tile is not None else None
        ),
    )


class AddedTileNotes:
    """加槓で加えた牌を1局分覚え、盤面の副露へ書き添える。

    副露には4枚の組しかなく、赤牌を含むとどれを加えたか分からない。盤面同士の
    差分からは推測せず、加槓の通知や記録された選択から分かった牌だけを使う。
    """

    def __init__(self) -> None:
        self._added: dict[tuple[str, str], str] = {}

    def clear(self) -> None:
        self._added.clear()

    def note(self, seat_name: str, tile: str) -> None:
        self._added[(seat_name, tile.removesuffix("r"))] = tile

    def annotate(self, board: GuiBoardView) -> GuiBoardView:
        if not self._added:
            return board
        return replace(
            board,
            seats=tuple(
                replace(
                    seat,
                    melds=tuple(self._annotated(seat.name, m) for m in seat.melds),
                )
                for seat in board.seats
            ),
        )

    def _annotated(self, seat_name: str, meld: GuiMeldView) -> GuiMeldView:
        if meld.type_label != KAKAN_LABEL or meld.called_tile is None:
            return meld
        added = self._added.get((seat_name, meld.called_tile.removesuffix("r")))
        if added is None:
            return meld
        others = list(meld.tiles)
        others.remove(meld.called_tile)
        if added not in others:
            raise GuiProjectionError(f"added tile is not in the kakan: {added}")
        return replace(meld, added_tile=added)


def _position(seat: Seat, viewer_seat: Seat) -> TablePosition:
    viewer_index = SEAT_ORDER.index(viewer_seat)
    seat_index = SEAT_ORDER.index(seat)
    return TABLE_POSITIONS[(seat_index - viewer_index) % len(SEAT_ORDER)]


def orient_board(board: GuiBoardView, seat_name: str) -> GuiBoardView:
    """指定した固定席が手前に来るよう、席の並びだけを回した卓を返す。

    手牌の持ち主や公開情報は変わらない。手牌は`hand_position`の席に残る。
    """
    anchor = next((seat for seat in board.seats if seat.name == seat_name), None)
    if anchor is None:
        raise GuiProjectionError(f"unknown seat: {seat_name!r}")
    offset = TABLE_POSITIONS.index(anchor.position)

    def turned(position: TablePosition) -> TablePosition:
        return TABLE_POSITIONS[(TABLE_POSITIONS.index(position) - offset) % 4]

    active = board.active_position
    return replace(
        board,
        seats=tuple(
            replace(seat, position=turned(seat.position)) for seat in board.seats
        ),
        hand_position=turned(board.hand_position),
        active_position=None if active is None else turned(active),
    )


def _dora_tile_labels(indicators: tuple[PublicTile, ...]) -> tuple[str, ...]:
    """表示牌が指すドラの牌label。対応規則はengineの公開関数へ委ねる。"""
    return tuple(
        format_tile(PublicTile(dora_tile_type(indicator.tile_type)))
        for indicator in indicators
    )


def build_gui_board_view(
    observation: SeatObservation,
    *,
    orientation_seat: Seat | None = None,
) -> GuiBoardView:
    """SeatObservationだけからviewer-relativeなGUI modelを構築する。

    `orientation_seat`は卓のどの席を手前(`bottom`)に置くかだけを決める表示上の
    指定であり、既定ではobservation自身のviewer seatになる。Human Playと
    Replayはこの既定のまま変わらない。live spectatorのように席ごとに卓を
    回したくないconsumerだけが固定席を渡す。表示する手牌は常にobservationが
    持つそのseat自身のplayer-safeな手牌であり、この指定では変わらない。
    """
    if not isinstance(observation, SeatObservation):
        raise TypeError("observation must be a SeatObservation")
    if orientation_seat is None:
        orientation_seat = observation.viewer_seat
    elif not isinstance(orientation_seat, Seat):
        raise TypeError("orientation_seat must be a Seat or None")

    sources = (
        ("scores", observation.scores),
        ("riichi_states", observation.riichi_states),
        ("melds", observation.melds),
        ("discards", observation.discards),
    )
    expected = set(Seat)
    for name, values in sources:
        if len(values) != len(expected) or {value.seat for value in values} != expected:
            raise GuiProjectionError(f"{name} must contain exactly one value per seat")
    scores = {value.seat: value.points for value in observation.scores}
    riichi = {value.seat: value.status for value in observation.riichi_states}
    melds = {value.seat: value.melds for value in observation.melds}
    discards = {value.seat: value.discards for value in observation.discards}
    # 直前の打牌は局内通番の最大値で決まる。snapshotの差分からは推測しない。
    latest_order = max(
        (discard.order for values in discards.values() for discard in values),
        default=-1,
    )

    seats = []
    for seat in Seat:
        try:
            riichi_label = _RIICHI_LABELS[riichi[seat]]
        except KeyError:
            raise GuiProjectionError(
                f"unsupported riichi status: {riichi[seat]!r}"
            ) from None
        seats.append(
            GuiSeatView(
                position=_position(seat, orientation_seat),
                label=round_seat_label(seat, observation.dealer_seat),
                score=scores[seat],
                riichi=riichi_label,
                melds=tuple(build_gui_meld_view(value) for value in melds[seat]),
                river=tuple(
                    _river_tile(value, latest_order=latest_order)
                    for value in sorted(discards[seat], key=lambda item: item.order)
                ),
                name=fixed_seat_name(seat),
                wind=seat_wind_label(seat, observation.dealer_seat)[:1],
                is_dealer=seat is observation.dealer_seat,
            )
        )

    try:
        decision_label = _DECISION_LABELS[observation.decision_kind]
    except KeyError:
        raise GuiProjectionError(
            f"unsupported decision kind: {observation.decision_kind!r}"
        ) from None

    sorted_hand = list(sorted(observation.hand_tiles, key=tile_sort_key))
    if observation.drawn_tile is not None:
        for index in range(len(sorted_hand) - 1, -1, -1):
            if sorted_hand[index] == observation.drawn_tile:
                sorted_hand.pop(index)
                break
        else:  # pragma: no cover - SeatObservation currently guards this contract.
            raise GuiProjectionError("drawn_tile must be present in hand_tiles")
    hand_tiles = tuple(format_tile(tile) for tile in sorted_hand)
    drawn_tile = (
        format_tile(observation.drawn_tile)
        if observation.drawn_tile is not None
        else None
    )
    round_name = (
        f"{format_wind(observation.prevailing_wind)}{observation.hand_number}局"
    )
    viewer_position = _position(observation.viewer_seat, orientation_seat)
    return GuiBoardView(
        round_label=f"{round_name} {observation.honba}本場",
        decision_label=decision_label,
        center_detail=(
            f"供託 {observation.riichi_sticks}本 / "
            f"残り山 {observation.remaining_live_wall_count}枚"
        ),
        dora_indicators=tuple(
            format_tile(tile) for tile in observation.dora_indicators
        ),
        seats=tuple(seats),
        hand_tiles=hand_tiles,
        drawn_tile=drawn_tile,
        round_name=round_name,
        honba=observation.honba,
        riichi_sticks=observation.riichi_sticks,
        live_wall_remaining=observation.remaining_live_wall_count,
        hand_position=viewer_position,
        active_position=viewer_position,
        dora_tiles=_dora_tile_labels(observation.dora_indicators),
    )


def _action_presentation(
    option: ActionDescriptor,
) -> tuple[ActionKind, str, tuple[str, ...], str | None]:
    """button用の(種別, 見出し, 晒す牌, 鳴く牌)。未知のvariantはfail closeする。"""
    if isinstance(option, DiscardActionDescriptor):
        return ("discard", "ツモ切り" if option.is_tsumogiri else "打牌", (), None)
    if isinstance(option, PassActionDescriptor):
        return ("pass", "パス", (), None)
    if isinstance(option, RiichiActionDescriptor):
        return ("riichi", "立直", (), None)
    if isinstance(option, NineTerminalsActionDescriptor):
        return ("draw", "九種九牌", (), None)
    if isinstance(option, TsumoActionDescriptor):
        return ("win", "ツモ", (format_tile(option.tile),), None)
    if isinstance(option, RonActionDescriptor):
        return ("win", "ロン", (format_tile(option.tile),), None)
    if isinstance(option, AnkanActionDescriptor):
        return ("call", "暗槓", tuple(format_tile(tile) for tile in option.tiles), None)
    if isinstance(option, KakanActionDescriptor):
        return ("call", "加槓", (format_tile(option.tile),), None)
    for descriptor_type, title in (
        (ChiActionDescriptor, "チー"),
        (PonActionDescriptor, "ポン"),
        (DaiminkanActionDescriptor, "大明槓"),
    ):
        if isinstance(option, descriptor_type):
            tiles = sorted((option.tile, *option.consumed_tiles), key=tile_sort_key)
            return (
                "call",
                title,
                tuple(format_tile(tile) for tile in tiles),
                format_tile(option.tile),
            )
    raise UnsupportedActionDescriptorError(
        f"unsupported ActionDescriptor type: {type(option).__name__}"
    )


def build_gui_action_views(
    options: tuple[ActionDescriptor, ...],
) -> tuple[GuiActionView, ...]:
    """legal option順を維持したGUI button modelを構築する。"""
    try:
        values = tuple(options)
    except TypeError:
        raise TypeError("options must be iterable") from None
    if not values:
        raise ValueError("options must not be empty")
    if any(not is_action_descriptor(value) for value in values):
        raise TypeError("options must contain only current ActionDescriptor values")

    views = []
    for index, option in enumerate(values):
        try:
            label = format_action_descriptor(option)
        except UnsupportedActionDescriptorError:
            raise
        if isinstance(option, DiscardActionDescriptor):
            style: ActionStyle = "tsumogiri" if option.is_tsumogiri else "discard"
            tile_label = format_tile(option.tile)
        elif isinstance(option, PassActionDescriptor):
            style = "pass"
            tile_label = None
        else:
            style = "action"
            tile_label = None
        kind, title, tiles, called_tile = _action_presentation(option)
        views.append(
            GuiActionView(
                option_index=index,
                label=label,
                style=style,
                tile_label=tile_label,
                kind=kind,
                title=title,
                tiles=tiles,
                called_tile=called_tile,
            )
        )
    return tuple(views)
