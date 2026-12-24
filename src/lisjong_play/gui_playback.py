"""worker eventを、人が目で追える速さの表示へ並べ直すTk非依存の状態機械。

engineは止めずに先へ進めてよいが、画面はAIの打牌を1手ずつ見せたい。ここは
届いたeventを順番どおりに取り出し、「いま見せる卓」「声の見出し」「次へ進む
までの間」だけを決める。間の長さは表示専用で、engineにもPolicyにも渡さない。

選択肢の自動回答もここで判定する。対象は次の3つだけで、和了(ロン・ツモ)を
見送る自動化は持たない。

- パスしか選べない反応(選択の余地がない)
- ツモ切りしか選べない手番(立直後など、選択の余地がない)。設定で切れる
- 「鳴きなし」を選んだときの、鳴きとパスだけの反応
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from lisjong_play.gui_model import GuiActionView, GuiBoardView
from lisjong_play.gui_progress import (
    AddedTileTracker,
    GuiProgress,
    GuiProgressError,
    apply_gui_progress,
    build_opening_board,
    seat_position,
)
from lisjong_play.gui_result import GuiRoundResultView
from lisjong_play.table_scene import Announcement

#: 画面の選択肢と、打牌1回を見せる秒数。
PLAYBACK_SPEEDS: tuple[tuple[str, float], ...] = (
    ("即時", 0.0),
    ("速い", 0.18),
    ("標準", 0.4),
    ("ゆっくり", 0.85),
)
DEFAULT_SPEED = "標準"

# 打牌1回を1とした、出来事ごとの間の長さ。
_HOLDS = {
    "discard": 1.0,
    "call": 1.6,
    "kan_declared": 1.4,
    "kan_confirmed": 0.6,
    "riichi_declared": 1.8,
    "riichi_established": 0.0,
    "riichi_failed": 0.0,
    "dora": 0.6,
}
_OWN_HOLD = 0.5
_OPENING_HOLD = 1.0
_WIN_HOLD = 2.6
_DRAW_HOLD = 1.2


@dataclass(frozen=True)
class AutomationSettings:
    decline_calls: bool = False
    discard_drawn: bool = True


def forced_pass(actions: Sequence[GuiActionView]) -> int | None:
    """選択の余地がないpassだけの反応なら、そのoption index。"""
    if len(actions) == 1 and actions[0].style == "pass":
        return actions[0].option_index
    return None


def automatic_choice(
    actions: Sequence[GuiActionView], settings: AutomationSettings
) -> int | None:
    """設定に従って自動で答えるoption index。答えないならNone。"""
    forced = forced_pass(actions)
    if forced is not None:
        return forced
    if settings.discard_drawn and len(actions) == 1 and actions[0].style == "tsumogiri":
        return actions[0].option_index
    if settings.decline_calls and {action.kind for action in actions} == {
        "call",
        "pass",
    }:
        return next(action.option_index for action in actions if action.style == "pass")
    return None


@dataclass(frozen=True)
class PlaybackStep:
    """1件の出来事を見せる指示。`hold`は打牌1回を1とした長さ。"""

    board: GuiBoardView | None
    announcements: tuple[Announcement, ...] = ()
    hold: float = 0.0


class TablePlayback:
    """表示中の卓と、次の正規盤面へ持ち越す見出し・間を管理する。"""

    def __init__(self) -> None:
        self.board: GuiBoardView | None = None
        self._deferred_hold = 0.0
        self._pending_seats: list[tuple[str, str]] = []
        self._interim = False
        self._added_tiles = AddedTileTracker()

    def reset(self) -> None:
        """局が替わったので、前の局の卓へは何も反映しない。"""
        self.board = None
        self._interim = False
        self._pending_seats = []
        self._deferred_hold = 0.0
        self._added_tiles.clear()

    def open_round(
        self, board: GuiBoardView, facts: Sequence[GuiProgress]
    ) -> PlaybackStep | None:
        """最初の正規盤面より前に起きた`facts`を、配牌直後の卓から見せ始める。

        その卓を確かに作れないときはNoneを返し、何も変えない。
        """
        opening = build_opening_board(board, facts)
        if opening is None:
            return None
        self.board = opening
        self._interim = True
        return PlaybackStep(opening, (), _OPENING_HOLD)

    def progress(self, progress: GuiProgress) -> PlaybackStep:
        """engineが届けた出来事を1件反映する。

        見せている盤面がないか、出来事を反映できないときは推測で補わず、見出し
        と間を次の盤面へ持ち越す。
        """
        hold = _HOLDS[progress.kind]
        self._added_tiles.observe(progress)
        board = self.board
        if board is not None and self._interim:
            try:
                updated = apply_gui_progress(board, progress)
            except GuiProgressError:
                self._interim = False
            else:
                position = seat_position(updated, progress.seat)
                if position == updated.hand_position:
                    # 自分の操作は結果を知っているので、長く待たせない。
                    hold = min(hold, _OWN_HOLD)
                self.board = self._added_tiles.annotate(
                    replace(updated, active_position=position)
                )
                announcements = (
                    (Announcement(position, progress.announcement),)
                    if progress.announcement
                    else ()
                )
                return PlaybackStep(self.board, announcements, hold)
        if progress.announcement:
            self._pending_seats.append((progress.seat, progress.announcement))
        self._deferred_hold = max(self._deferred_hold, hold)
        return PlaybackStep(board)

    def snapshot(self, board: GuiBoardView, *, own_decision: bool) -> PlaybackStep:
        """engine由来の正規盤面で、途中経過を必ず置き換える。

        選択の余地がないパスだけの盤面は`own_decision=False`とし、手番の表示を
        直前に動いた席のまま残す。
        """
        previous = self.board
        carried = tuple(
            Announcement(seat_position(board, name), text)
            for name, text in self._pending_seats
        )
        hold = self._deferred_hold
        self._pending_seats = []
        self._deferred_hold = 0.0
        self._interim = True
        if not own_decision:
            active = None if previous is None else previous.active_position
            if active is None:
                active = next(
                    (
                        seat.position
                        for seat in board.seats
                        if any(cell.is_latest for cell in seat.river)
                    ),
                    board.active_position,
                )
            board = replace(board, active_position=active)
        self.board = board = self._added_tiles.annotate(board)
        return PlaybackStep(board, carried, hold)

    def round_end(self, result: GuiRoundResultView) -> PlaybackStep:
        """結果画面を開く前に、和了の声と直前の打牌を見せる。"""
        board = self.board
        if board is None or not result.wins:
            return PlaybackStep(board, (), _DRAW_HOLD)
        announcements = tuple(
            Announcement(seat_position(board, win.name), win.method)
            for win in result.wins
        )
        return PlaybackStep(board, announcements, _WIN_HOLD)
