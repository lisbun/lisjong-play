"""レビュー記録test用の合成データ。実在の対局・プレーヤーの値は使わない。

2局・5判断の最小の記録で、別の手、同じ牌、評価なし、鳴きの見送り、立直、放銃、
点数不明の最終局を1つずつ含む。`record()`はArenaの`ReviewRecord`と同じ属性だけを
持つ値で、`document()`はArenaのreaderで検証できるJSON値である。
"""

from dataclasses import replace
from types import SimpleNamespace

from lisjong.policy_contract import (
    Discard,
    DiscardAction,
    PassAction,
    PonAction,
    RiichiAction,
    RiichiState,
    RoundState,
    Seat,
    TileCategory,
    Wind,
)

from tests._riichilab_fixtures import policy_input, tile

SEAT = Seat.SEAT_1
EAST = tile(TileCategory.HONOR, 1)
WHITE = tile(TileCategory.HONOR, 5)
SEVEN_PIN = tile(TileCategory.PINZU, 7)
DISPLAY_NAME = "合成</script>プレーヤー"
ATTRIBUTION = "合成データの帰属表示"


def _discard(target, *, tsumogiri=False):
    return DiscardAction(actor=SEAT, tile=target, tsumogiri=tsumogiri)


def _tile_value(target) -> dict:
    return {
        "category": target.tile_type.category.value,
        "is_red": target.is_red,
        "rank": target.tile_type.rank,
    }


def _efficiency(legal_actions, *, first_shanten=1) -> dict:
    """合法な打牌ごとに値の違う、計算していない固定値。"""
    discards = []
    for index, action in enumerate(legal_actions):
        if isinstance(action, DiscardAction):
            remaining = 4 - index
            discards.append(
                {
                    "action_index": index,
                    "effective_tiles": [
                        {"category": "manzu", "rank": 9, "remaining": remaining}
                    ],
                    "shanten": first_shanten + index,
                    "ukeire_count": remaining,
                }
            )
    return {"discards": discards, "shanten": 1}


def _input(round_index: int):
    # 立直の宣言牌の位置は新しい記録形式だけが要求するため、立直者のいない卓にする。
    source = policy_input(seat=SEAT)
    players = tuple(
        replace(player, riichi=RiichiState.NONE) for player in source.players
    )
    if round_index == 0:
        return replace(source, players=players)
    return replace(
        source,
        players=players,
        round=RoundState(
            round_wind=Wind.SOUTH,
            hand_number=4,
            dealer_seat=Seat.SEAT_3,
            honba=1,
            riichi_sticks=0,
            dora_indicators=(tile(TileCategory.MANZU, 5, is_red=True),),
            live_wall_tiles_remaining=30,
        ),
    )


def _reaction_input(round_index: int):
    source = _input(round_index)
    players = list(source.players)
    players[0] = replace(
        players[0],
        discards=(Discard(tile(TileCategory.PINZU, 4), False, 0, None),),
    )
    concealed = list(source.own_hand.concealed_tiles)
    concealed.remove(SEVEN_PIN)
    return replace(
        source,
        players=tuple(players),
        own_hand=replace(
            source.own_hand, concealed_tiles=tuple(concealed), drawn_tile=None
        ),
    )


def _specifications():
    """(局, 種別, 入力, 合法手, 実際の手の位置, 参考AIの手の位置か理由)。"""
    turn = (_discard(EAST), _discard(WHITE))
    pon = PonAction(
        actor=SEAT,
        target=Seat.SEAT_0,
        called_tile=tile(TileCategory.PINZU, 4),
        consumed_tiles=(tile(TileCategory.PINZU, 4), tile(TileCategory.PINZU, 4)),
    )
    same_tile = (_discard(SEVEN_PIN), _discard(SEVEN_PIN, tsumogiri=True))
    return (
        (0, "turn", _input(0), turn, 1, 0),
        (0, "call_response", _reaction_input(0), (PassAction(actor=SEAT), pon), 0, 1),
        (0, "turn", _input(0), same_tile, 0, 1),
        (1, "turn", _input(1), (_discard(EAST), RiichiAction(actor=SEAT)), 1, 1),
        (1, "turn", _input(1), turn, 0, "timeout"),
    )


def _policy_choice(legal_actions, actual_index, selected) -> dict:
    if isinstance(selected, str):
        return {"detail": None, "reason": selected, "status": "not_evaluated"}
    actual, policy = legal_actions[actual_index], legal_actions[selected]
    if actual == policy:
        agreement = "exact"
    elif isinstance(actual, DiscardAction) and actual.tile == policy.tile:
        agreement = "same_tile"
    else:
        agreement = "different"
    return {
        "action_index": selected,
        "agreement": agreement,
        "elapsed_ms": 5,
        "status": "evaluated",
    }


def _round_answers() -> list[dict]:
    return [
        {
            "dealer_seat": 0,
            "draw": None,
            "end_scores": [33000, 17000, 25000, 25000],
            "end_scores_source": "next_round_start",
            "hand_number": 1,
            "honba": 0,
            "riichi_sticks": 1,
            "round_index": 0,
            "round_wind": "east",
            "start_scores": [25000, 25000, 25000, 25000],
            "subject_result": "deal_in",
            "subject_score_delta": -8000,
            "wins": [
                {
                    "deltas": [8000, -8000, 0, 0],
                    "from_seat": 1,
                    "ura_dora_indicators": [_tile_value(EAST)],
                    "winner": 0,
                    "winning_tile": _tile_value(WHITE),
                }
            ],
        },
        {
            "dealer_seat": 3,
            "draw": {"deltas": None, "reason": None},
            "end_scores": None,
            "end_scores_source": None,
            "hand_number": 4,
            "honba": 1,
            "riichi_sticks": 0,
            "round_index": 1,
            "round_wind": "south",
            "start_scores": [33000, 17000, 25000, 25000],
            "subject_result": "draw",
            "subject_score_delta": None,
            "wins": [],
        },
    ]


def record() -> SimpleNamespace:
    decisions, values, other_hands = [], [], []
    hidden = _tile_value(tile(TileCategory.SOUZU, 5, is_red=True))
    for index, (round_index, kind, source, legal, actual, selected) in enumerate(
        _specifications()
    ):
        value = {
            "actual_action_index": actual,
            "actual_is_implicit_pass": isinstance(legal[actual], PassAction),
            "decision_index": index,
            "efficiency": _efficiency(legal),
            "kind": kind,
            "policy_choice": _policy_choice(legal, actual, selected),
            "round_index": round_index,
        }
        values.append(value)
        decisions.append(
            SimpleNamespace(
                round_index=round_index,
                kind=kind,
                policy_input=source,
                legal_actions=legal,
                actual_action=legal[actual],
                policy_action=None if isinstance(selected, str) else legal[selected],
                value=value,
            )
        )
        other_hands.append(
            {
                "decision_index": index,
                "other_hands": [
                    {"concealed_tiles": [hidden], "seat": seat} for seat in (0, 2, 3)
                ],
            }
        )
    game_id = "00000000-0000-4000-8000-000000000060"
    return SimpleNamespace(
        subject_seat=SEAT,
        decisions=tuple(decisions),
        document={
            "answers": {
                "decisions": other_hands,
                "final": {
                    "published_score": None,
                    "scores": None,
                    "subject_rank": None,
                    "subject_rank_source": None,
                },
                "rounds": _round_answers(),
            },
            "created_at": "2026-12-26T00:00:00+00:00",
            "decisions": values,
            "evaluation": {"time_limit_ms": 60000, "workers": 1},
            "game": {
                "game_id": game_id,
                "game_type": None,
                "game_url": f"https://riichi.dev/games/{game_id}",
                "played_at": None,
                "round_count": 2,
            },
            "independent_evaluation_exclusion": {
                "game_id": game_id,
                "note": "合成",
                "scope": "whole_table",
            },
            "policy": {
                "catalog_identity": "synthetic-policy",
                "configuration": {},
                "configuration_digest": "synthetic-digest",
                "note": "参考意見",
                "policy_class": "SyntheticPolicy",
            },
            "runtime": {
                "arena_revision": "synthetic-arena",
                "dependencies": {"lisjong": "synthetic-lisjong"},
            },
            "schema": "lisjong-arena-riichilab-seat-review",
            "schema_version": 1,
            "source": {
                "license": {
                    "attribution": ATTRIBUTION,
                    "change_notice": "合成の変更表示",
                    "id": "CC-BY-4.0",
                    "notes": ["合成の注記"],
                    "redistribution": "合成の再配布条件",
                    "terms_url": "https://riichi.dev/terms",
                    "url": "https://creativecommons.org/licenses/by/4.0/",
                },
                "log_byte_count": 1,
                "log_origin": "local_file",
                "log_sha256": "0" * 64,
                "log_url": None,
            },
            "subject": {
                "display_name": DISPLAY_NAME,
                "kind": None,
                "name_confirmed_by_log": None,
                "player_id": None,
                "seat": int(SEAT),
            },
            "unresolved": {},
        },
    )


def document() -> dict:
    """Arenaのwire形式。`lisjong_arena.riichilab_review`のある環境でだけ使う。"""
    from lisjong_arena.riichilab_review.record import action_value, policy_input_value

    source = record()
    for decision in source.decisions:
        decision.value["policy_input"] = policy_input_value(decision.policy_input)
        decision.value["legal_actions"] = [
            action_value(action, "legal_actions") for action in decision.legal_actions
        ]
    return source.document
