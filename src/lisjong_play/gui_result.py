"""局結果・半荘結果のfactを、結果画面用の表示modelへ変換する。

engineが確定した和了・精算・順位だけを並べ替えて持つ。得点・役・ドラを
ここで計算し直さず、欠けている値を補わない。
"""

from dataclasses import dataclass

from lisjong_engine.round_completion import (
    MatchCompletionFact,
    RoundCompletionFact,
    RoundCompletionScoreCandidate,
    RoundCompletionWinner,
    RoundOutcomeKind,
)
from lisjong_engine.score import ScoreLimit
from lisjong_engine.seat import Seat

from lisjong_play.formatting import (
    format_seat,
    format_tile,
    format_wind,
    tile_sort_key,
)
from lisjong_play.gui_model import GuiMeldView, build_gui_meld_view
from lisjong_play.renderer import (
    UnsupportedDeliveryItemError,
    score_limit_label,
    win_method_label,
    yaku_value_label,
    yakuman_units_label,
)
from lisjong_play.seat_display import round_seat_label

_ABORTIVE_LABELS = {
    "nine_terminals": "九種九牌",
    "four_winds": "四風連打",
    "four_kans": "四開槓",
    "four_riichi": "四家立直",
    "triple_ron": "三家和",
}
_END_REASON_LABELS = {
    "bankruptcy": "トビ終了",
    "dealer_win": "親の和了やめ",
    "dealer_tenpai": "親の聴牌やめ",
    "target_reached": "規定点到達",
    "final_round": "最終局終了",
}


@dataclass(frozen=True)
class GuiScoreLine:
    """1席分の点数移動。`before`は局開始時の点数で、`delta`は立直棒も含む。"""

    name: str
    label: str
    before: int
    delta: int
    after: int
    note: str = ""


@dataclass(frozen=True)
class GuiWinView:
    """1人分の和了。`hand_tiles`は和了牌を除いた手牌。"""

    name: str
    label: str
    method: str
    source: str | None
    hand_tiles: tuple[str, ...]
    winning_tile: str | None
    melds: tuple[GuiMeldView, ...]
    yaku: tuple[tuple[str, str], ...]
    value: str
    limit: str
    points: str
    other_interpretations: int = 0


@dataclass(frozen=True)
class GuiRoundResultView:
    title: str
    headline: str
    detail: str
    wins: tuple[GuiWinView, ...]
    dora_indicators: tuple[str, ...]
    ura_indicators: tuple[str, ...]
    scores: tuple[GuiScoreLine, ...]
    has_next_round: bool


@dataclass(frozen=True)
class GuiRankLine:
    rank: int
    name: str
    points: int
    final_points: str


@dataclass(frozen=True)
class GuiMatchResultView:
    reason: str
    ranks: tuple[GuiRankLine, ...]


def _points_label(candidate: RoundCompletionScoreCandidate) -> str:
    if candidate.ron_payment is not None:
        return f"{candidate.ron_payment:,}点"
    if candidate.tsumo_dealer_payment is None:
        return f"{candidate.tsumo_non_dealer_payment:,}点オール"
    return (
        f"親 {candidate.tsumo_dealer_payment:,} / "
        f"子 {candidate.tsumo_non_dealer_payment:,}点"
    )


def _yaku_lines(
    candidate: RoundCompletionScoreCandidate,
) -> tuple[tuple[str, str], ...]:
    lines = [(yaku.japanese_name, yaku_value_label(yaku)) for yaku in candidate.yaku]
    dora = candidate.dora_count
    if dora is not None:
        lines.extend(
            (name, f"{count}翻")
            for name, count in (
                ("ドラ", dora.visible),
                ("槓ドラ", dora.kan),
                ("赤ドラ", dora.red),
                ("裏ドラ", dora.ura),
                ("槓裏ドラ", dora.kan_ura),
            )
            if count
        )
    return tuple(lines)


def _win_view(fact: RoundCompletionFact, winner: RoundCompletionWinner) -> GuiWinView:
    name = format_seat(winner.seat)
    label = round_seat_label(winner.seat, fact.dealer_seat)
    method = win_method_label(winner.win_method)
    source = None if fact.source_seat is None else format_seat(fact.source_seat)
    if winner.winning_tile is None:
        # 詳細を持たないwinnerは、和了者と方法だけを示す。
        return GuiWinView(name, label, method, source, (), None, (), (), "", "", "")
    concealed = list(sorted(winner.concealed_tiles, key=tile_sort_key))
    concealed.remove(winner.winning_tile)
    candidate = winner.max_score_candidates[0]
    if candidate.yakuman_units is not None:
        value, limit = "", yakuman_units_label(candidate.yakuman_units)
    else:
        value = f"{candidate.total_han}翻 {candidate.rounded_fu}符"
        limit = (
            ""
            if candidate.score_limit is ScoreLimit.NONE
            else score_limit_label(candidate.score_limit)
        )
    return GuiWinView(
        name=name,
        label=label,
        method=method,
        source=source,
        hand_tiles=tuple(format_tile(tile) for tile in concealed),
        winning_tile=format_tile(winner.winning_tile),
        melds=tuple(build_gui_meld_view(meld) for meld in winner.declared_melds),
        yaku=_yaku_lines(candidate),
        value=value,
        limit=limit,
        points=_points_label(candidate),
        other_interpretations=len(winner.max_score_candidates) - 1,
    )


def _notes(fact: RoundCompletionFact) -> dict[Seat, str]:
    notes = {
        winner.seat: win_method_label(winner.win_method) for winner in fact.winners
    }
    if fact.source_seat is not None:
        notes[fact.source_seat] = "放銃"
    for seat in fact.tenpai_seats:
        notes[seat] = "聴牌"
    for seat in fact.nagashi_mangan_seats:
        notes[seat] = "流し満貫"
    return notes


def build_gui_round_result(fact: RoundCompletionFact) -> GuiRoundResultView:
    if not isinstance(fact, RoundCompletionFact):
        raise TypeError("fact must be a RoundCompletionFact")
    detail = ""
    if fact.outcome is RoundOutcomeKind.WIN:
        headline = win_method_label(fact.winners[0].win_method)
        if fact.source_seat is not None:
            detail = f"{format_seat(fact.source_seat)} が放銃"
    elif fact.outcome is RoundOutcomeKind.EXHAUSTIVE_DRAW:
        headline = "流局"
        names = "・".join(format_seat(seat) for seat in fact.tenpai_seats)
        detail = f"聴牌: {names}" if names else "全員ノーテン"
    elif fact.outcome is RoundOutcomeKind.ABORTIVE_DRAW:
        headline = "途中流局"
        if fact.abortive_reason is not None:
            reason = fact.abortive_reason.value
            detail = _ABORTIVE_LABELS.get(reason, reason)
    else:  # pragma: no cover - enum exhaustiveness guard
        raise UnsupportedDeliveryItemError(f"unsupported outcome: {fact.outcome!r}")

    notes = _notes(fact)
    after = {score.seat: score.points for score in fact.scores_after}
    indicators = fact.revealed_dora_indicators
    return GuiRoundResultView(
        title=(
            f"{format_wind(fact.prevailing_wind)}{fact.hand_number}局 {fact.honba}本場"
        ),
        headline=headline,
        detail=detail,
        wins=tuple(_win_view(fact, winner) for winner in fact.winners),
        dora_indicators=()
        if indicators is None
        else tuple(format_tile(t) for t in (*indicators.visible, *indicators.kan)),
        ura_indicators=()
        if indicators is None
        else tuple(format_tile(t) for t in (*indicators.ura, *indicators.kan_ura)),
        scores=tuple(
            GuiScoreLine(
                name=format_seat(delta.seat),
                label=round_seat_label(delta.seat, fact.dealer_seat),
                before=after[delta.seat] - delta.delta,
                delta=delta.delta,
                after=after[delta.seat],
                note=notes.get(delta.seat, ""),
            )
            for delta in fact.point_deltas
        ),
        has_next_round=fact.has_next_round,
    )


def build_gui_match_result(fact: MatchCompletionFact) -> GuiMatchResultView:
    if not isinstance(fact, MatchCompletionFact):
        raise TypeError("fact must be a MatchCompletionFact")
    points = {score.seat: score.points for score in fact.final_scores}
    reason = fact.end_reason.value
    return GuiMatchResultView(
        reason=_END_REASON_LABELS.get(reason, reason),
        ranks=tuple(
            GuiRankLine(
                rank=result.rank,
                name=format_seat(result.seat),
                points=points[result.seat],
                # engineの最終ポイントは0.1ポイント単位の整数。
                final_points=f"{result.final_points / 10:+.1f}",
            )
            for result in sorted(fact.final_results, key=lambda item: item.rank)
        ),
    )
