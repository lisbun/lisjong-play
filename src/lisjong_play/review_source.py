"""Arenaのレビュー記録を、HTML表示用の値へ投影するpure source(Issue #60)。

記録の形式と検証は`lisjong-arena`が所有する(lisjong-arena #663)。ここは
`lisjong_arena.riichilab_review.record`のstrict loaderだけを入口にし、JSONを
独自にparseしない。loaderはRiichiEnvをimportしない。

向聴数・受入・参考AIの手・局結果は、記録にある値をそのまま使う。ここで行う計算は、
記録済みの2値の差と件数の集計だけである。参考AIと違う手を誤りとは扱わず、
「評価なし」を一致に含めない。記録で`null`の値は「不明」と示し、0にしない。

盤面(`board`)は対象席に見えていた`PolicyInput`だけから作り、対局後に分かる
他家の手牌は別の値(`other_hands`)として渡す。
"""

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lisjong.policy_contract import (
    AnkanAction,
    ChiAction,
    DaiminkanAction,
    DiscardAction,
    KakanAction,
    KyuushuKyuuhaiAction,
    PassAction,
    PonAction,
    RiichiAction,
    RonAction,
    Tile,
    TileCategory,
    TileType,
    TsumoAction,
)

from lisjong_play.gui_model import AddedTileNotes, GuiBoardView, GuiProjectionError
from lisjong_play.policy_input_board import (
    ROUND_WIND_LABELS,
    SEAT_NAMES,
    PolicyInputProjectionError,
    action_label,
    build_policy_input_board_view,
    seat_index,
    seat_name,
    tile_label,
)

UNKNOWN = "不明"

#: 絞り込みの種別。表示順でもある。
CATEGORY_LABELS = {
    "discard": "打牌",
    "call": "鳴き",
    "riichi": "立直",
    "pass": "見送り",
    "other": "和了・九種九牌",
}
_ACTION_CATEGORIES = {
    DiscardAction: "discard",
    ChiAction: "call",
    PonAction: "call",
    DaiminkanAction: "call",
    AnkanAction: "call",
    KakanAction: "call",
    RiichiAction: "riichi",
    PassAction: "pass",
    RonAction: "other",
    TsumoAction: "other",
    KyuushuKyuuhaiAction: "other",
}

NOT_EVALUATED = "not_evaluated"
#: 参考AIとの関係。良し悪しを表す語は使わない。
AGREEMENT_LABELS = {
    "exact": "同じ手",
    "same_tile": "同じ牌（手出し・ツモ切りだけが違う）",
    "different": "別の手",
    NOT_EVALUATED: "評価なし",
}
_REASON_LABELS = {
    "single_legal_action": "選択肢が1つ",
    "timeout": "時間上限を超えた",
    "policy_error": "参考AIが例外を出した",
    "worker_failed": "評価用のprocessが落ちた",
}
_SUBJECT_RESULT_LABELS = {
    "ron_win": "和了（ロン）",
    "tsumo_win": "和了（ツモ）",
    "deal_in": "放銃",
    "opponent_ron": "他家のロン",
    "opponent_tsumo": "他家のツモ",
    "draw": "流局",
}

_END_GAME_NOTE = (
    "最終局の終了点は対局終了時の記録値です。"
    "残った供託などの精算を含むかは確認できていません。"
)


class ReviewLoadError(PolicyInputProjectionError):
    """レビュー記録を安全に開けない場合。一部だけの表示には落とさない。"""


@dataclass(frozen=True)
class EffectiveTile:
    tile: str
    remaining: int


@dataclass(frozen=True)
class DiscardEfficiency:
    """記録にある、1つの打牌の向聴数と受入。"""

    shanten_text: str
    ukeire_count: int
    effective_tiles: tuple[EffectiveTile, ...]


@dataclass(frozen=True)
class OtherHand:
    """対局後に分かる他家1席の手牌。盤面には混ぜない。"""

    seat: str
    tiles: tuple[str, ...]


@dataclass(frozen=True)
class ReviewFrame:
    """対象席の1判断。"""

    index: int
    round_index: int
    board: GuiBoardView
    categories: tuple[str, ...]
    agreement: str
    agreement_text: str
    actual_text: str
    policy_text: str
    current_shanten_text: str
    actual_efficiency: DiscardEfficiency | None
    policy_efficiency: DiscardEfficiency | None
    difference_text: str
    other_hands: tuple[OtherHand, ...]


@dataclass(frozen=True)
class ReviewRound:
    """1局。対象席の判断が1つもなければ`first_frame_index`は`None`。"""

    index: int
    label: str
    is_deal_in: bool
    result_label: str
    delta_text: str
    detail_text: str
    first_frame_index: int | None


@dataclass(frozen=True)
class ReviewTimeline:
    summary_text: str
    source_text: str
    frames: tuple[ReviewFrame, ...]
    rounds: tuple[ReviewRound, ...]


def _lookup(table: dict[Any, str], key: Any, context: str) -> str:
    try:
        return table[key]
    except KeyError:
        raise ReviewLoadError(f"未知の{context}です: {key!r}") from None


def _label(category: str, rank: int, *, is_red: bool = False) -> str:
    try:
        tile = Tile(TileType(TileCategory(category), rank), is_red=is_red)
    except (TypeError, ValueError) as error:
        raise ReviewLoadError(f"未知の牌です: {category!r} {rank!r}") from error
    return tile_label(tile)


def _tile_value_label(value: dict[str, Any]) -> str:
    return _label(value["category"], value["rank"], is_red=value["is_red"])


def _shanten_text(shanten: int) -> str:
    if shanten < 0:
        return "和了形"
    return "聴牌" if shanten == 0 else f"{shanten}向聴"


def _points(value: int | None) -> str:
    return UNKNOWN if value is None else f"{value:,}点"


def _signed(value: int) -> str:
    return f"{value:+,}" if value else "±0"


def _signed_points(value: int | None) -> str:
    return UNKNOWN if value is None else f"{_signed(value)}点"


def _discard_entry(value: dict[str, Any], action_index: int) -> dict[str, Any] | None:
    for entry in value["efficiency"]["discards"]:
        if entry["action_index"] == action_index:
            return entry
    return None


def _efficiency(entry: dict[str, Any] | None) -> DiscardEfficiency | None:
    if entry is None:
        return None
    return DiscardEfficiency(
        shanten_text=_shanten_text(entry["shanten"]),
        ukeire_count=entry["ukeire_count"],
        effective_tiles=tuple(
            EffectiveTile(_label(item["category"], item["rank"]), item["remaining"])
            for item in entry["effective_tiles"]
        ),
    )


def _difference_text(
    actual: dict[str, Any] | None, policy: dict[str, Any] | None
) -> str:
    """記録済みの2値の差。どちらかが打牌でなければ比べない。"""
    if actual is None or policy is None:
        return ""
    shanten = actual["shanten"] - policy["shanten"]
    ukeire = actual["ukeire_count"] - policy["ukeire_count"]
    text = f"差（実際 − 参考AI）: 向聴数 {_signed(shanten)} / 受入 {_signed(ukeire)}枚"
    if shanten:
        text += "\n向聴数が違うため、受入の枚数は単純に比べられません。"
    return text


def _frame(
    decision: Any,
    answer: dict[str, Any],
    index: int,
    added_tiles: AddedTileNotes,
) -> ReviewFrame:
    value = decision.value
    choice = value["policy_choice"]
    actual, policy = decision.actual_action, decision.policy_action
    actual_text = action_label(actual)
    actual_entry = _discard_entry(value, value["actual_action_index"])
    if policy is None:
        agreement = NOT_EVALUATED
        policy_text = AGREEMENT_LABELS[agreement]
        policy_entry = None
        reason = _lookup(_REASON_LABELS, choice["reason"], "「評価なし」の理由")
        agreement_text = f"{policy_text}（{reason}）"
    else:
        agreement = choice["agreement"]
        policy_text = action_label(policy)
        policy_entry = _discard_entry(value, choice["action_index"])
        agreement_text = _lookup(AGREEMENT_LABELS, agreement, "参考AIとの関係")
    categories = {
        _lookup(_ACTION_CATEGORIES, type(action), "行動")
        for action in (actual, policy)
        if action is not None
    }
    return ReviewFrame(
        index=index,
        round_index=decision.round_index,
        board=added_tiles.annotate(
            build_policy_input_board_view(
                decision.policy_input, decision_label=f"実際の手: {actual_text}"
            )
        ),
        categories=tuple(key for key in CATEGORY_LABELS if key in categories),
        agreement=agreement,
        agreement_text=agreement_text,
        actual_text=actual_text,
        policy_text=policy_text,
        current_shanten_text=_shanten_text(value["efficiency"]["shanten"]),
        actual_efficiency=_efficiency(actual_entry),
        policy_efficiency=_efficiency(policy_entry),
        difference_text=_difference_text(actual_entry, policy_entry),
        other_hands=tuple(
            OtherHand(
                seat=SEAT_NAMES[hand["seat"]],
                tiles=tuple(
                    _tile_value_label(tile) for tile in hand["concealed_tiles"]
                ),
            )
            for hand in answer["other_hands"]
        ),
    )


def _by_seat(values: Sequence[int], *, signed: bool = False) -> str:
    form = _signed_points if signed else _points
    return " / ".join(
        f"{name} {form(value)}" for name, value in zip(SEAT_NAMES, values, strict=True)
    )


def _outcome_lines(answer: dict[str, Any]) -> list[str]:
    lines = []
    for win in answer["wins"]:
        source = win["from_seat"]
        way = "ツモ" if source is None else f"ロン、放銃 {SEAT_NAMES[source]}"
        tile = win["winning_tile"]
        won = UNKNOWN if tile is None else _tile_value_label(tile)
        lines.append(f"和了 {SEAT_NAMES[win['winner']]}（{way}） 和了牌 {won}")
        if win["ura_dora_indicators"]:
            ura = " ".join(_tile_value_label(t) for t in win["ura_dora_indicators"])
            lines.append(f"裏ドラ表示牌: {ura}")
        if win["deltas"] is not None:
            lines.append(f"点数移動: {_by_seat(win['deltas'], signed=True)}")
    draw = answer["draw"]
    if draw is not None:
        lines.append(f"流局 理由: {draw['reason'] or UNKNOWN}")
        if draw["deltas"] is not None:
            lines.append(f"点数移動: {_by_seat(draw['deltas'], signed=True)}")
    return lines


def _round(answer: dict[str, Any], frames: Sequence[ReviewFrame]) -> ReviewRound:
    index = answer["round_index"]
    result = answer["subject_result"]
    end = answer["end_scores"]
    delta = _signed_points(answer["subject_score_delta"])
    wind = _lookup(ROUND_WIND_LABELS, answer["round_wind"], "場風")
    return ReviewRound(
        index=index,
        label=f"{wind}{answer['hand_number']}局 {answer['honba']}本場",
        is_deal_in=result == "deal_in",
        result_label=_lookup(_SUBJECT_RESULT_LABELS, result, "局の結果"),
        delta_text=delta,
        detail_text="\n".join(
            [
                *_outcome_lines(answer),
                f"開始点: {_by_seat(answer['start_scores'])}",
                f"終了点: {UNKNOWN if end is None else _by_seat(end)}",
                f"対象席の収支（立直の供託を含む）: {delta}",
                *(
                    [_END_GAME_NOTE]
                    if answer["end_scores_source"] == "end_game"
                    else []
                ),
            ]
        ),
        first_frame_index=next(
            (frame.index for frame in frames if frame.round_index == index), None
        ),
    )


def _summary_text(
    document: dict[str, Any],
    seat: int,
    frames: Sequence[ReviewFrame],
    rounds: Sequence[ReviewRound],
) -> str:
    name = document["subject"]["display_name"] or "名前なし"
    final = document["answers"]["final"]
    rank = final["subject_rank"]
    score = final["published_score"]
    if score is None and final["scores"] is not None:
        score = final["scores"][seat]
    counts = Counter(frame.agreement for frame in frames)
    lines = [
        f"対象席: {SEAT_NAMES[seat]}（{name}）",
        f"順位: {UNKNOWN if rank is None else f'{rank}位'}",
        f"最終点: {_points(score)}",
        f"放銃局: {'、'.join(r.label for r in rounds if r.is_deal_in) or 'なし'}",
        f"判断: {len(frames)}件",
        *(f"　{label}: {counts[key]}件" for key, label in AGREEMENT_LABELS.items()),
        "参考AIの手は正解ではありません。違う手が誤りとは限りません。",
    ]
    missing = sum(document["unresolved"].values())
    if missing:
        lines.append(f"注意: 復元できず、ここに含まれない判断が{missing}件あります。")
    return "\n".join(lines)


def _revision(source: Any, key: str) -> str:
    """readerは`runtime`の中身を検証しないため、文字列でなければ「不明」とする。"""
    value = source.get(key) if isinstance(source, dict) else None
    return value if isinstance(value, str) else UNKNOWN


def _source_text(document: dict[str, Any]) -> str:
    game, source, policy = document["game"], document["source"], document["policy"]
    terms = source["license"]
    runtime = document["runtime"]
    return "\n".join(
        [
            terms["attribution"],
            terms["change_notice"],
            f"ライセンス: {terms['id']}",
            *([] if terms["url"] is None else [terms["url"]]),
            f"再配布: {terms['redistribution']}",
            f"規約: {terms['terms_url']}",
            *terms["notes"],
            f"対局: {game['game_url']}",
            f"対局日時: {game['played_at'] or UNKNOWN}",
            f"牌譜: {source['log_url'] or UNKNOWN}",
            f"牌譜のSHA-256: {source['log_sha256']}",
            f"参考AI: {policy['catalog_identity']}（{policy['policy_class']}）",
            policy["note"],
            f"参考AIの設定のdigest: {policy['configuration_digest']}",
            f"lisjong: {_revision(runtime.get('dependencies'), 'lisjong')}",
            f"lisjong-arena: {_revision(runtime, 'arena_revision')}",
            f"1判断の時間上限: {document['evaluation']['time_limit_ms']:,}ms",
        ]
    )


def build_review_timeline(record: Any) -> ReviewTimeline:
    """検証済みのレビュー記録から、表示用の値を作る。"""
    try:
        return _build(record)
    except ReviewLoadError:
        raise
    except (PolicyInputProjectionError, GuiProjectionError) as error:
        raise ReviewLoadError(str(error)) from error


def _require_same_round(policy_input: Any, answer: dict[str, Any], index: int) -> None:
    state = policy_input.round
    if (
        state.round_wind.value,
        state.hand_number,
        state.honba,
        seat_index(state.dealer_seat),
    ) != (
        answer["round_wind"],
        answer["hand_number"],
        answer["honba"],
        answer["dealer_seat"],
    ):
        raise ReviewLoadError(f"判断{index + 1}の局が、局結果と一致しません")


def _build(record: Any) -> ReviewTimeline:
    document = record.document
    answers = document["answers"]
    frames: list[ReviewFrame] = []
    added_tiles = AddedTileNotes()
    current_round: int | None = None
    for index, (decision, answer) in enumerate(
        zip(record.decisions, answers["decisions"], strict=True)
    ):
        _require_same_round(
            decision.policy_input, answers["rounds"][decision.round_index], index
        )
        if decision.round_index != current_round:
            added_tiles.clear()
            current_round = decision.round_index
        frames.append(_frame(decision, answer, index, added_tiles))
        actual = decision.actual_action
        if isinstance(actual, KakanAction):
            added_tiles.note(seat_name(actual.actor), tile_label(actual.added_tile))
    if not frames:
        raise ReviewLoadError("記録に表示できる判断がありません")
    rounds = tuple(_round(item, frames) for item in answers["rounds"])
    return ReviewTimeline(
        summary_text=_summary_text(
            document, seat_index(record.subject_seat), frames, rounds
        ),
        source_text=_source_text(document),
        frames=tuple(frames),
        rounds=rounds,
    )


def _default_loader(path: str | Path) -> Any:
    try:
        from lisjong_arena.riichilab_review.record import load_review_record
    except ModuleNotFoundError as error:
        raise ReviewLoadError(
            "このlisjong-arenaはレビュー記録を読めません"
            "（lisjong-arena #663以降のrevisionが必要です）"
        ) from error
    return load_review_record(path)


def load_review_timeline(
    path: str | Path, *, loader: Callable[[str | Path], Any] = _default_loader
) -> ReviewTimeline:
    """レビュー記録をstrictに読み、表示用の値へ投影する。"""
    try:
        record = loader(path)
    except ReviewLoadError:
        raise
    except Exception as error:
        raise ReviewLoadError(f"{type(error).__name__}: {error}") from error
    return build_review_timeline(record)
