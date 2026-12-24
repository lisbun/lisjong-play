"""Human Play GUI。engineはworker thread、画面はTk main threadで動かす。

この画面が持つのは表示と入力の受け渡しだけである。

- 合法手・点数・進行は`lisjong_engine`が決め、GUIは渡された選択肢から選ぶ。
- AIの打牌を1手ずつ見せる間は`TablePlayback`が決め、engineへは影響しない。
- 局結果・半荘結果・開始設定・操作説明は、卓と同じCanvasへ重ねて描く。
"""

import argparse
import random
import threading
import time
import traceback
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from functools import partial
from typing import Any, cast

from lisjong_play.gui_board import GUI_RIVER_LEGEND, GuiBoardRenderer
from lisjong_play.gui_bridge import (
    DecisionRequested,
    GuiBridgeError,
    GuiEvent,
    GuiSessionBridge,
    MatchCompleted,
    ProgressDelivered,
    RoundCompleted,
    SessionFailed,
    SessionFinished,
    run_gui_worker,
)
from lisjong_play.gui_playback import (
    DEFAULT_SPEED,
    PLAYBACK_SPEEDS,
    AutomationSettings,
    PlaybackStep,
    TablePlayback,
    automatic_choice,
    forced_pass,
)
from lisjong_play.gui_result import GuiMatchResultView
from lisjong_play.gui_shell import (
    HIGHLIGHT,
    SURFACE_RAISED,
    TEXT,
    GuiUnavailableError,
    TableShell,
    apply_theme,
    bind_shortcuts,
    load_tk,
    open_root,
    typing_in_field,
)
from lisjong_play.overlay_scene import (
    COMMAND_CLOSE_HELP,
    COMMAND_CONTINUE,
    COMMAND_MENU,
    COMMAND_NEW_SEED,
    COMMAND_OPPONENT,
    COMMAND_RANDOM_SEED,
    COMMAND_REPLAY_SEED,
    COMMAND_SHOW_TABLE,
    COMMAND_START,
    COMMAND_WIN,
    OpponentCard,
    build_help_scene,
    build_match_result_scene,
    build_round_result_scene,
    build_start_scene,
    seed_field_rect,
)
from lisjong_play.session import (
    DEFAULT_OPPONENT,
    DEFAULT_SEED,
    OPPONENT_CHOICES,
    OpponentName,
)
from lisjong_play.table_scene import (
    Scene,
    SceneOptions,
    action_keys,
    panel_actions,
)

OPPONENT_CARDS = (
    OpponentCard(
        "minimal",
        "minimal",
        ("和了できるときだけ和了し、", "ほかは決まった順に選ぶ", "動作確認向けの相手"),
    ),
    OpponentCard(
        "combined",
        "combined",
        ("牌の受け入れと打点で進め、", "立直には現物で守る", "鳴かずに門前で打つ"),
    ),
    OpponentCard(
        "yakuhai-call",
        "yakuhai-call",
        ("打点と守りの判断に加え、", "役牌から鳴いて進める", "実験中の相手"),
    ),
)
_PROMPTS = {
    "自摸番": "あなたの番です。捨てる牌を選んでください",
    "立直宣言牌選択": "立直して捨てる牌を選んでください",
}
_NEXT_ROUND_MESSAGE = "次の局を準備しています…"
_START_MESSAGE = "配牌しています…"
_RETURN_TO_RESULT_PROMPT = "クリックか Enter で結果へ戻る"
# 演出を飛ばすclickが、直後に現れた手牌やbuttonへ当たるのを防ぐ秒数。
_INPUT_GUARD_SECONDS = 0.2
_RESULT_GUARD_SECONDS = 0.6
_RANDOM_SEED_LIMIT = 1_000_000_000
_OWN_NAME = "P1"


@dataclass(frozen=True)
class _RoundResultReady:
    """和了の演出が終わり、局結果を開く順番になったことを表す内部event。"""

    event: RoundCompleted


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lisjong-play-gui",
        description="Human EAST vs selected Policy x3 のGUIを起動します。",
    )
    parser.add_argument(
        "--opponent",
        choices=OPPONENT_CHOICES,
        default=DEFAULT_OPPONENT,
        help=f"initial AI opponent Policy (default: {DEFAULT_OPPONENT})",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=DEFAULT_SEED,
        help=f"initial deterministic match seed (default: {DEFAULT_SEED})",
    )
    return parser


class _TkGuiApplication:
    """Tk main threadだけでwidgetを操作するHuman Play画面。"""

    _POLL_INTERVAL_MS = 30

    def __init__(
        self,
        root: Any,
        *,
        tk: Any,
        ttk: Any,
        messagebox: Any,
        scrolledtext: Any,
        seed: int,
        opponent: OpponentName,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._root = root
        self._tk = tk
        self._ttk = ttk
        self._messagebox = messagebox
        self._clock = clock
        self._bridge: GuiSessionBridge | None = None
        self._worker: threading.Thread | None = None
        self._playback = TablePlayback()
        self._queue: deque[GuiEvent | _RoundResultReady] = deque()
        self._resume_at = 0.0
        self._input_ready_at = 0.0
        self._skipping = False
        self._request: DecisionRequested | None = None
        self._round_result: RoundCompleted | None = None
        self._win_index = 0
        self._viewing_table = False
        self._match_result: GuiMatchResultView | None = None
        self._menu_visible = False
        self._help_visible = False
        self._opening: list[ProgressDelivered] = []
        self._closed = False
        self._session_seed = seed

        self._font_family = apply_theme(root, ttk)
        self._shell = TableShell(
            root, ttk=ttk, scrolledtext=scrolledtext, side_title="対局の記録"
        )
        self._renderer = GuiBoardRenderer(
            tk,
            self._shell.table_area,
            on_select_action=self._select_with_pointer,
            on_command=self._run_with_pointer,
            on_background_click=self._advance_by_click,
            font_family=self._font_family,
        )
        self._renderer.canvas.pack(fill="both", expand=True)
        self._build_toolbar()
        self._seed_var = tk.StringVar(value=str(seed))
        self._opponent = opponent
        self._seed_entry = tk.Entry(
            self._renderer.canvas,
            textvariable=self._seed_var,
            background=SURFACE_RAISED,
            foreground=TEXT,
            insertbackground=TEXT,
            highlightthickness=1,
            highlightcolor=HIGHLIGHT,
            relief="flat",
            justify="center",
        )
        self._seed_entry.bind("<Return>", lambda _event: self._start_session())
        self._bind_keys()
        root.protocol("WM_DELETE_WINDOW", self._close)
        self._show_menu()
        self._renderer.preload_faces()
        root.after(self._POLL_INTERVAL_MS, self._poll_events)

    # -- 画面の組み立て -----------------------------------------------------

    def _build_toolbar(self) -> None:
        ttk, bar = self._ttk, self._shell.toolbar
        self._status_var = self._tk.StringVar(value="")
        ttk.Label(bar, textvariable=self._status_var).pack(side="left")
        self._leave_button = ttk.Button(
            bar, text="対局をやめる", command=self._leave_session, takefocus=0
        )
        self._leave_button.pack(side="right", padx=(12, 0))
        ttk.Button(bar, text="操作説明", command=self._show_help, takefocus=0).pack(
            side="right", padx=(6, 0)
        )
        ttk.Button(bar, text="記録", command=self._shell.toggle_side, takefocus=0).pack(
            side="right", padx=(16, 0)
        )
        self._speed_var = self._tk.StringVar(value=DEFAULT_SPEED)
        speed = ttk.Combobox(
            bar,
            textvariable=self._speed_var,
            values=[label for label, _ in PLAYBACK_SPEEDS],
            state="readonly",
            width=8,
            takefocus=0,
        )
        speed.pack(side="right")
        # 選び終えたらfocusを卓へ戻し、矢印keyで速度が変わり続けないようにする。
        speed.bind(
            "<<ComboboxSelected>>", lambda _event: self._renderer.canvas.focus_set()
        )
        ttk.Label(bar, text="演出", style="Muted.TLabel").pack(
            side="right", padx=(16, 6)
        )
        self._confirm_var = self._tk.BooleanVar(value=False)
        self._decline_var = self._tk.BooleanVar(value=False)
        self._drawn_var = self._tk.BooleanVar(value=True)
        for text, variable, command in (
            ("2回クリックで打牌", self._confirm_var, self._apply_confirmation),
            ("立直後は自動ツモ切り", self._drawn_var, self._apply_automation),
            ("鳴きなし", self._decline_var, self._apply_automation),
        ):
            ttk.Checkbutton(
                bar, text=text, variable=variable, command=command, takefocus=0
            ).pack(side="right", padx=(10, 0))

    def _bind_keys(self) -> None:
        bindings: dict[str, Callable[[], None]] = {
            "<Left>": lambda: self._move(-1),
            "<Right>": lambda: self._move(1),
            "<Return>": self._confirm,
            "<KP_Enter>": self._confirm,
            "<space>": self._fast_forward,
            "<Escape>": self._escape,
            "<F1>": self._show_help,
            "<F11>": self._shell.toggle_fullscreen,
            "<Key-l>": self._shell.toggle_side,
            "<Key-p>": lambda: self._press("P"),
        }
        for digit in range(1, 10):
            bindings[f"<Key-{digit}>"] = lambda key=str(digit): self._press(key)
        bind_shortcuts(
            self._root, bindings, blocked=lambda: typing_in_field(self._root)
        )

    # -- 重ねる画面 ---------------------------------------------------------

    def _refresh_overlay(self) -> None:
        """いま重ねるべき画面を1つだけ選ぶ。操作説明を最前面に置く。

        結果画面は開いた時点の内容を持たせ、後から変わる状態を参照しない。
        """
        build: Callable[[int, int], Scene] | None = None
        if self._help_visible:
            build = partial(build_help_scene, GUI_RIVER_LEGEND)
        elif self._menu_visible:
            build = self._build_menu
        elif self._match_result is not None:
            build = partial(
                build_match_result_scene, self._match_result, own_name=_OWN_NAME
            )
        elif self._round_result is not None and not self._viewing_table:
            build = partial(
                build_round_result_scene,
                self._round_result.result,
                win_index=self._win_index,
            )
        if self._help_visible or not self._menu_visible:
            self._seed_entry.place_forget()
        self._renderer.show_overlay(build)

    def _build_menu(self, width: int, height: int) -> Scene:
        x, y, across, down = seed_field_rect(width, height)
        self._seed_entry.configure(font=(self._font_family, -max(9, down // 2)))
        self._seed_entry.place(x=x, y=y, width=across, height=down)
        return build_start_scene(OPPONENT_CARDS, self._opponent, width, height)

    def _show_menu(self) -> None:
        self._menu_visible = True
        self._match_result = None
        self._renderer.show_message("")
        self._status_var.set("対戦相手と seed を選んでください")
        self._leave_button.configure(state="disabled")
        self._refresh_overlay()
        self._renderer.canvas.focus_set()

    def _show_help(self) -> None:
        self._help_visible = True
        self._refresh_overlay()

    def _run_with_pointer(self, command: str) -> None:
        if self._clock() >= self._input_ready_at:
            self._run_command(command)

    def _run_command(self, command: str) -> None:
        if command == COMMAND_CLOSE_HELP:
            self._help_visible = False
            self._refresh_overlay()
        elif command == COMMAND_START:
            self._start_session()
        elif command == COMMAND_RANDOM_SEED:
            self._randomize_seed()
        elif command.startswith(COMMAND_OPPONENT):
            self._opponent = cast(OpponentName, command.removeprefix(COMMAND_OPPONENT))
            self._refresh_overlay()
        elif command == COMMAND_CONTINUE:
            self._continue_after_round()
        elif command == COMMAND_SHOW_TABLE:
            self._viewing_table = True
            self._renderer.update_options(
                announcements=(), prompt=_RETURN_TO_RESULT_PROMPT
            )
            self._refresh_overlay()
        elif command.startswith(COMMAND_WIN):
            self._win_index = int(command.removeprefix(COMMAND_WIN))
            self._refresh_overlay()
        elif command == COMMAND_REPLAY_SEED:
            self._seed_var.set(str(self._session_seed))
            self._start_session()
        elif command == COMMAND_NEW_SEED:
            self._randomize_seed()
            self._start_session()
        elif command == COMMAND_MENU:
            self._end_session()
            self._show_menu()
        else:
            raise AssertionError(f"unknown command: {command}")

    def _randomize_seed(self) -> None:
        self._seed_var.set(str(random.randrange(_RANDOM_SEED_LIMIT)))

    # -- 対局の開始と終了 ---------------------------------------------------

    def _start_session(self) -> None:
        try:
            seed = int(self._seed_var.get().strip())
        except ValueError:
            self._messagebox.showerror(
                "入力エラー", "seed は整数で入力してください。", parent=self._root
            )
            return
        self._end_session()
        self._session_seed = seed
        self._menu_visible = False
        self._match_result = None
        self._refresh_overlay()
        self._renderer.show_message(_START_MESSAGE)
        self._renderer.canvas.focus_set()
        self._shell.log.clear()
        self._shell.log.append(f"対局開始: {self._opponent} ×3 / seed={seed}")
        self._status_var.set(f"{self._opponent} ×3  /  seed {seed}")
        self._leave_button.configure(state="normal")
        self._bridge = GuiSessionBridge()
        self._worker = threading.Thread(
            target=run_gui_worker,
            kwargs={"bridge": self._bridge, "seed": seed, "opponent": self._opponent},
            name="lisjong-play-engine",
            daemon=True,
        )
        self._worker.start()

    def _end_session(self) -> None:
        """待機中のworkerを解放し、対局ごとの表示状態を捨てる。"""
        if self._bridge is not None:
            self._bridge.close()
        self._bridge = None
        self._worker = None
        self._queue.clear()
        self._playback.reset()
        self._request = None
        self._round_result = None
        self._viewing_table = False
        self._skipping = False
        self._resume_at = 0.0
        self._opening.clear()

    def _abort_session(self, message: str) -> None:
        """対局を続けられないときに、理由を示して開始画面へ戻す。"""
        self._shell.log.append(f"ERROR: {message}", separator=True)
        self._end_session()
        self._messagebox.showerror("対局エラー", message, parent=self._root)
        if not self._closed:
            self._show_menu()

    def _leave_session(self) -> None:
        if self._bridge is None:
            return
        if not self._messagebox.askyesno(
            "対局をやめる",
            "この半荘を終了して、設定画面へ戻りますか？",
            parent=self._root,
        ):
            return
        self._end_session()
        self._show_menu()

    def _close(self) -> None:
        self._closed = True
        if self._bridge is not None:
            self._bridge.close()
        self._root.destroy()

    # -- eventの受け取りと演出 ----------------------------------------------

    def _poll_events(self) -> None:
        try:
            self._advance()
        finally:
            if not self._closed:
                self._root.after(self._POLL_INTERVAL_MS, self._poll_events)

    def _receive(self, event: GuiEvent) -> None:
        """選択の余地がないパスにはすぐ答え、表示だけを順番待ちへ入れる。"""
        self._queue.append(event)
        if isinstance(event, DecisionRequested):
            automatic = forced_pass(event.actions)
            if automatic is not None:
                self._answer(event, automatic)

    def _advance(self) -> None:
        """届いたeventを受け取り、見せる間が過ぎた分だけ表示へ進める。

        想定外の例外を見過ごすと、eventを失ったまま選択を待つworkerと画面が両方
        止まる。対局を終えて理由を示す。
        """
        bridge = self._bridge
        if bridge is None:
            return
        try:
            for event in bridge.drain_events():
                self._receive(event)
            while (
                self._queue
                and self._round_result is None
                and self._clock() >= self._resume_at
            ):
                self._present(self._queue.popleft())
        except Exception as error:
            traceback.print_exc()
            self._abort_session(f"{type(error).__name__}: {error}")

    def _hold(self, units: float) -> None:
        seconds = 0.0 if self._skipping else units * self._seconds_per_discard()
        self._resume_at = self._clock() + seconds

    def _seconds_per_discard(self) -> float:
        return dict(PLAYBACK_SPEEDS)[self._speed_var.get()]

    def _present(self, event: GuiEvent | _RoundResultReady) -> None:
        if isinstance(event, ProgressDelivered):
            if self._playback.board is None:
                # 局の最初の盤面が届くまでは見せる卓がない。届いてから順に見せる。
                self._opening.append(event)
                return
            self._log_progress(event)
            self._show_step(self._playback.progress(event.progress))
            return
        if isinstance(event, DecisionRequested):
            self._present_decision(event)
            return
        if isinstance(event, RoundCompleted):
            if self._playback.board is None:
                self._log_round(event.result.title)
                for early in self._take_opening():
                    self._log_progress(early)
            self._show_step(self._playback.round_end(event.result))
            self._queue.appendleft(_RoundResultReady(event))
            return
        if isinstance(event, _RoundResultReady):
            self._shell.log.append(event.event.text, separator=True)
            self._round_result = event.event
            self._win_index = 0
            self._viewing_table = False
            self._skipping = False
            self._input_ready_at = self._clock() + _RESULT_GUARD_SECONDS
            self._refresh_overlay()
            return
        if isinstance(event, MatchCompleted):
            self._shell.log.append(event.text, separator=True)
            self._match_result = event.result
            self._input_ready_at = self._clock() + _RESULT_GUARD_SECONDS
            self._refresh_overlay()
            return
        if isinstance(event, SessionFinished):
            self._end_session()
            self._leave_button.configure(state="disabled")
            return
        if isinstance(event, SessionFailed):
            self._abort_session(event.message)
            return
        raise AssertionError(f"unknown GUI event: {type(event).__name__}")

    def _show_step(self, step: PlaybackStep) -> None:
        if step.board is not None:
            self._renderer.render_board(
                step.board, options=SceneOptions(announcements=step.announcements)
            )
        self._hold(step.hold)

    def _present_decision(self, event: DecisionRequested) -> None:
        if self._playback.board is None:
            self._log_round(event.board.round_label)
            opening = self._take_opening()
            facts = [early.progress for early in opening]
            step = self._playback.open_round(event.board, facts) if facts else None
            if step is not None:
                self._queue.extendleft(reversed((*opening, event)))
                self._show_step(step)
                return
            for early in opening:
                self._log_progress(early)
                self._playback.progress(early.progress)
        if forced_pass(event.actions) is not None:
            # 答えは受け取った時点で返してある。正規の盤面だけを反映する。
            self._show_step(self._playback.snapshot(event.board, own_decision=False))
            return
        step = self._playback.snapshot(event.board, own_decision=True)
        automatic = automatic_choice(event.actions, self._automation())
        if automatic is not None:
            self._show_step(replace(step, hold=max(step.hold, 0.6)))
            self._answer(event, automatic)
            return
        self._skipping = False
        self._request = event
        self._input_ready_at = self._clock() + _INPUT_GUARD_SECONDS
        assert step.board is not None
        self._renderer.render_board(
            step.board,
            event.actions,
            options=SceneOptions(prompt=_PROMPTS.get(event.board.decision_label, "")),
        )

    def _take_opening(self) -> list[ProgressDelivered]:
        opening, self._opening = self._opening, []
        return opening

    def _log_progress(self, event: ProgressDelivered) -> None:
        self._shell.log.append(event.text.removeprefix("進行: "))

    def _log_round(self, label: str) -> None:
        self._shell.log.append(f"── {label} ──", separator=True)

    # -- 入力 ---------------------------------------------------------------

    def _automation(self) -> AutomationSettings:
        return AutomationSettings(
            decline_calls=self._decline_var.get(), discard_drawn=self._drawn_var.get()
        )

    def _apply_automation(self) -> None:
        """設定を変えた時点で待っている選択にも、すぐ適用する。"""
        request = self._request
        if request is not None:
            automatic = automatic_choice(request.actions, self._automation())
            if automatic is not None:
                self._choose_action(automatic)

    def _apply_confirmation(self) -> None:
        self._renderer.confirm_discards = self._confirm_var.get()

    def _answer(self, request: DecisionRequested, option_index: int) -> None:
        bridge = self._bridge
        if bridge is None:
            return
        try:
            bridge.choose_action(request.request_id, option_index)
        except GuiBridgeError as error:
            self._messagebox.showerror("操作エラー", str(error), parent=self._root)

    def _choose_action(self, option_index: int) -> None:
        request = self._request
        if request is None:
            return
        self._request = None
        self._answer(request, option_index)
        board = self._playback.board
        if board is not None:
            self._renderer.render_board(board)

    def _select_with_pointer(self, option_index: int) -> None:
        if self._clock() >= self._input_ready_at:
            self._choose_action(option_index)

    def _press(self, key: str) -> None:
        """画面のbuttonに表示しているkeyと同じ選択肢だけを選ぶ。"""
        request = self._request
        if (
            request is None
            or self._renderer.overlay_visible
            or self._clock() < self._input_ready_at
        ):
            return
        for shown, action in action_keys(panel_actions(request.actions)):
            if shown == key:
                self._choose_action(action.option_index)
                return

    def _move(self, step: int) -> None:
        if self._help_visible:
            return
        if self._menu_visible:
            index = (OPPONENT_CHOICES.index(self._opponent) + step) % len(
                OPPONENT_CHOICES
            )
            self._opponent = OPPONENT_CHOICES[index]
            self._refresh_overlay()
            return
        result = self._round_result
        if result is not None and not self._viewing_table:
            if len(result.result.wins) > 1:
                self._win_index = (self._win_index + step) % len(result.result.wins)
                self._refresh_overlay()
            return
        if self._request is not None:
            self._renderer.move_selection(step)

    def _confirm(self) -> None:
        if self._help_visible:
            self._run_command(COMMAND_CLOSE_HELP)
        elif self._menu_visible:
            self._start_session()
        elif self._match_result is not None:
            if self._clock() >= self._input_ready_at:
                self._run_command(COMMAND_NEW_SEED)
        elif self._round_result is not None:
            if self._viewing_table:
                self._return_to_result()
            elif self._clock() >= self._input_ready_at:
                self._continue_after_round()
        elif self._request is not None:
            selected = self._renderer.selected_option
            if selected is not None:
                self._choose_action(selected)

    def _escape(self) -> None:
        if self._help_visible:
            self._run_command(COMMAND_CLOSE_HELP)
        else:
            self._shell.leave_fullscreen()

    def _advance_by_click(self) -> None:
        if self._viewing_table:
            self._return_to_result()
        else:
            self._fast_forward()

    def _return_to_result(self) -> None:
        self._viewing_table = False
        self._refresh_overlay()

    def _fast_forward(self) -> None:
        """次に自分が選ぶ場面か局結果まで、演出の間を飛ばす。"""
        if self._bridge is None or self._request is not None:
            return
        if self._renderer.overlay_visible or self._round_result is not None:
            return
        self._skipping = True
        self._resume_at = 0.0
        self._advance()

    def _continue_after_round(self) -> None:
        finished = self._round_result
        if finished is None:
            return
        self._round_result = None
        self._viewing_table = False
        self._playback.reset()
        self._resume_at = 0.0
        self._refresh_overlay()
        if finished.confirmation_id is not None:
            self._renderer.show_message(_NEXT_ROUND_MESSAGE)
            bridge = self._bridge
            if bridge is not None:
                try:
                    bridge.confirm_round(finished.confirmation_id)
                except GuiBridgeError as error:
                    self._messagebox.showerror(
                        "操作エラー", str(error), parent=self._root
                    )


def launch_gui(*, seed: int, opponent: OpponentName) -> None:
    """Tk rootを生成し、Human Play GUIを起動する。"""
    tk, ttk, messagebox, scrolledtext, _ = load_tk()
    root = open_root(tk, title="lisjong-play")
    _TkGuiApplication(
        root,
        tk=tk,
        ttk=ttk,
        messagebox=messagebox,
        scrolledtext=scrolledtext,
        seed=seed,
        opponent=opponent,
    )
    root.mainloop()


def main(
    argv: Sequence[str] | None = None,
    *,
    error_writer: Callable[[str], None] | None = None,
) -> int:
    args = _parser().parse_args(argv)
    writer = error_writer if error_writer is not None else print
    try:
        launch_gui(seed=args.seed, opponent=args.opponent)
    except GuiUnavailableError as error:
        writer(f"GUIを起動できません: {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
