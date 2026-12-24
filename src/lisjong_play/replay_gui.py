"""Arena durable local game recordを既存GUIで再生する牌譜Replay Viewer。

Replay中はlisjong-engineのgame executionもPolicy executionも起動しない。
盤面描画は live Human Playと同じ`GuiBoardRenderer`と同じ牌画像registryを使う。
auto-play timerはTk main threadの`after`だけで駆動し、pauseとwindow closeで
必ずcancelする。navigation stateはTk widgetではなく`ReplayController`が持つ。
"""

import argparse
from collections.abc import Callable, Sequence
from typing import Any

from lisjong_play.gui_board import GuiBoardRenderer
from lisjong_play.gui_model import GuiBoardView, orient_board
from lisjong_play.gui_shell import (
    GuiUnavailableError,
    TableShell,
    apply_theme,
    bind_shortcuts,
    load_tk,
    open_root,
    typing_in_field,
)
from lisjong_play.replay_controller import (
    SPEED_CHOICES,
    ReplayControlError,
    ReplayController,
)
from lisjong_play.replay_source import (
    ReplayLoadError,
    ReplayTimeline,
    load_replay_timeline,
)
from lisjong_play.table_scene import SceneOptions

_NO_RECORD_MESSAGE = "牌譜を開いてください。"
_REJECTED_MESSAGE = "牌譜を読み込めませんでした。"
_DECIDING_SEAT_VIEW = "手番の席"
VIEWPOINTS = (_DECIDING_SEAT_VIEW, "P1", "P2", "P3", "P4")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lisjong-play-replay",
        description=("lisjong-arenaのdurable local game recordを既存GUIで再生します。"),
    )
    parser.add_argument(
        "path",
        nargs="?",
        default=None,
        help="durable record bundle directory (省略時はGUIから選択します)",
    )
    return parser


class _TkReplayApplication:
    """Tk main threadだけでwidgetを操作する牌譜Viewer。"""

    def __init__(
        self,
        root: Any,
        *,
        tk: Any,
        ttk: Any,
        messagebox: Any,
        scrolledtext: Any,
        filedialog: Any,
        initial_path: str | None = None,
        timeline_loader: Callable[[str], ReplayTimeline] = load_replay_timeline,
    ) -> None:
        self._root = root
        self._tk = tk
        self._ttk = ttk
        self._messagebox = messagebox
        self._filedialog = filedialog
        self._load_timeline = timeline_loader
        self._controller: ReplayController | None = None
        self._playback_job: Any = None

        family = apply_theme(root, ttk)
        self._shell = TableShell(
            root, ttk=ttk, scrolledtext=scrolledtext, side_title="結果と牌譜の情報"
        )
        self._board_renderer = GuiBoardRenderer(
            tk, self._shell.table_area, font_family=family
        )
        self._board_renderer.canvas.pack(fill="both", expand=True)
        self._build_toolbar()
        self._build_controls()
        bind_shortcuts(
            root,
            {
                "<Left>": self._to_previous,
                "<Right>": self._to_next,
                "<Prior>": self._to_previous_round,
                "<Next>": self._to_next_round,
                "<Home>": self._to_first,
                "<space>": self._toggle_playback,
                "<Key-v>": self._next_viewpoint,
                "<Key-l>": self._shell.toggle_side,
                "<F11>": self._shell.toggle_fullscreen,
                "<Escape>": self._leave_fullscreen,
            },
            blocked=lambda: typing_in_field(root),
        )
        root.protocol("WM_DELETE_WINDOW", self._close)
        self._board_renderer.show_message(_NO_RECORD_MESSAGE)
        self._board_renderer.preload_faces()
        if initial_path is not None:
            self._open_path(initial_path)

    def _build_toolbar(self) -> None:
        ttk, bar = self._ttk, self._shell.toolbar
        ttk.Button(
            bar, text="牌譜を開く", style="Primary.TButton", command=self._choose_record
        ).pack(side="left")
        self._status_var = self._tk.StringVar(value="")
        ttk.Label(bar, textvariable=self._status_var).pack(side="left", padx=12)
        ttk.Button(bar, text="記録", command=self._shell.toggle_side, takefocus=0).pack(
            side="right", padx=(16, 0)
        )
        self._view_var = self._tk.StringVar(value=_DECIDING_SEAT_VIEW)
        view = ttk.Combobox(
            bar,
            textvariable=self._view_var,
            values=list(VIEWPOINTS),
            state="readonly",
            width=9,
            takefocus=0,
        )
        view.pack(side="right")
        view.bind("<<ComboboxSelected>>", self._apply_viewpoint)
        ttk.Label(bar, text="手前に置く席", style="Muted.TLabel").pack(
            side="right", padx=(0, 6)
        )

    def _build_controls(self) -> None:
        ttk, controls = self._ttk, self._shell.add_controls()
        controls.columnconfigure(0, weight=1)
        self._scale = ttk.Scale(
            controls, from_=0, to=1, command=self._seek, takefocus=0
        )
        self._scale.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        row = ttk.Frame(controls)
        row.grid(row=1, column=0, sticky="ew")
        self._buttons: dict[str, Any] = {}
        for key, text, command in (
            ("first", "先頭", self._to_first),
            ("previous_round", "前の局", self._to_previous_round),
            ("previous", "1手戻る", self._to_previous),
            ("next", "1手進む", self._to_next),
            ("next_round", "次の局", self._to_next_round),
        ):
            button = ttk.Button(row, text=text, command=command, takefocus=0)
            button.pack(side="left", padx=(0, 6))
            self._buttons[key] = button
        self._play_button = ttk.Button(
            row,
            text="再生",
            style="Primary.TButton",
            command=self._toggle_playback,
            takefocus=0,
        )
        self._play_button.pack(side="left", padx=(10, 6))
        ttk.Label(row, text="速度").pack(side="left", padx=(10, 6))
        self._speed_var = self._tk.StringVar(value="1.0")
        self._speed_box = ttk.Combobox(
            row,
            textvariable=self._speed_var,
            values=[f"{speed}" for speed in SPEED_CHOICES],
            state="readonly",
            width=6,
            takefocus=0,
        )
        self._speed_box.pack(side="left")
        self._speed_box.bind("<<ComboboxSelected>>", self._apply_speed)
        self._position_var = self._tk.StringVar(value="")
        ttk.Label(row, textvariable=self._position_var, style="Muted.TLabel").pack(
            side="right"
        )
        self._set_controls_enabled(False)

    def _choose_record(self) -> None:
        path = self._filedialog.askdirectory(
            parent=self._root, title="durable record bundle directoryを選択"
        )
        if not path:
            return
        self._open_path(path)

    def _open_path(self, path: str) -> None:
        """strict loaderがrejectしたrecordはpartial replayとして表示しない。"""
        self._cancel_playback()
        try:
            timeline = self._load_timeline(path)
        except ReplayLoadError as error:
            self._controller = None
            self._set_controls_enabled(False)
            # rejectされたrecordが直前のrecordの盤面を残したまま見えないよう、
            # 表示中の卓も消す。
            self._board_renderer.show_message(_REJECTED_MESSAGE)
            self._status_var.set(_REJECTED_MESSAGE)
            self._set_info(str(error))
            self._messagebox.showerror("牌譜エラー", str(error), parent=self._root)
            return
        self._controller = ReplayController(timeline)
        self._speed_var.set(f"{self._controller.speed}")
        self._set_controls_enabled(True)
        self._status_var.set(f"seed={timeline.seed} / {timeline.game_mode}")
        self._scale.configure(to=max(1, len(timeline.frames) - 1))
        self._refresh()

    def _to_first(self) -> None:
        self._navigate(lambda controller: controller.to_first())

    def _to_previous(self) -> None:
        self._navigate(lambda controller: controller.to_previous())

    def _to_next(self) -> None:
        self._navigate(lambda controller: controller.to_next())

    def _to_previous_round(self) -> None:
        self._navigate(lambda controller: controller.to_previous_round())

    def _to_next_round(self) -> None:
        self._navigate(lambda controller: controller.to_next_round())

    def _seek(self, value: str) -> None:
        """位置sliderを動かした分だけ移動する。表示更新による変化は無視する。"""
        controller = self._controller
        if controller is None:
            return
        last = len(controller.timeline.frames) - 1
        index = max(0, min(last, round(float(value))))
        if index != controller.index:
            self._navigate(lambda target: target.to_index(index))

    def _next_viewpoint(self) -> None:
        index = (VIEWPOINTS.index(self._view_var.get()) + 1) % len(VIEWPOINTS)
        self._view_var.set(VIEWPOINTS[index])
        self._refresh()

    def _apply_viewpoint(self, _event: Any = None) -> None:
        self._board_renderer.canvas.focus_set()
        self._refresh()

    def _leave_fullscreen(self) -> None:
        self._shell.leave_fullscreen()

    def _navigate(self, move: Callable[[ReplayController], bool]) -> None:
        """手動navigationはauto-playを止めてからcursorを動かす。"""
        controller = self._controller
        if controller is None:
            return
        self._cancel_playback()
        controller.pause()
        move(controller)
        self._refresh()

    def _toggle_playback(self) -> None:
        controller = self._controller
        if controller is None:
            return
        if controller.playing:
            self._cancel_playback()
            controller.pause()
        else:
            controller.play()
            self._schedule_playback()
        self._refresh()

    def _schedule_playback(self) -> None:
        controller = self._controller
        if controller is None or not controller.playing:
            return
        self._cancel_playback()
        self._playback_job = self._root.after(
            controller.frame_interval_ms, self._playback_tick
        )

    def _playback_tick(self) -> None:
        self._playback_job = None
        controller = self._controller
        if controller is None:
            return
        controller.advance_for_playback()
        if controller.playing:
            self._schedule_playback()
        self._refresh()

    def _cancel_playback(self) -> None:
        job = self._playback_job
        if job is None:
            return
        self._playback_job = None
        self._root.after_cancel(job)

    def _apply_speed(self, _event: Any = None) -> None:
        # 選択欄にfocusが残ると、再生のkey操作が効かなくなる。
        self._board_renderer.canvas.focus_set()
        controller = self._controller
        if controller is None:
            return
        try:
            controller.set_speed(self._speed_var.get())
        except ReplayControlError:
            self._speed_var.set(f"{controller.speed}")
            return
        if controller.playing:
            self._schedule_playback()

    def _refresh(self) -> None:
        controller = self._controller
        if controller is None:
            return
        position = controller.position()
        self._render(position.frame.board)
        self._scale.set(controller.index)
        self._position_var.set(
            f"{position.round.label}"
            f"  /  局 {position.round_number}/{position.round_count}"
            f"  /  手順 {position.frame_number}/{position.frame_count}"
            f"  /  step {position.frame.step_ordinal}"
        )
        self._play_button.configure(text="一時停止" if controller.playing else "再生")
        self._buttons["first"].configure(
            state="disabled" if position.at_first else "normal"
        )
        self._buttons["previous"].configure(
            state="disabled" if position.at_first else "normal"
        )
        self._buttons["next"].configure(
            state="disabled" if position.at_last else "normal"
        )
        self._set_info(
            "\n\n".join(
                (
                    position.round.result_text,
                    controller.timeline.final_result_text,
                    controller.timeline.metadata_text,
                )
            )
        )

    def _render(self, board: GuiBoardView) -> None:
        """手番の席を手前に置く既定の見せ方か、選んだ席に固定した卓で描く。"""
        viewpoint = self._view_var.get()
        if viewpoint == _DECIDING_SEAT_VIEW:
            options = SceneOptions(prompt=board.decision_label)
        else:
            board = orient_board(board, viewpoint)
            options = SceneOptions(large_hand=False, prompt=board.decision_label)
        self._board_renderer.render_board(board, options=options)

    def _set_controls_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        for button in self._buttons.values():
            button.configure(state=state)
        self._play_button.configure(state=state)
        self._speed_box.configure(state="readonly" if enabled else "disabled")
        self._scale.configure(state=state)
        if not enabled:
            self._position_var.set("")

    def _set_info(self, text: str) -> None:
        self._shell.log.replace(text)

    def _close(self) -> None:
        """closeでauto-play timerを必ず解放する。"""
        self._cancel_playback()
        if self._controller is not None:
            self._controller.pause()
        self._root.destroy()


def launch_replay_gui(*, path: str | None = None) -> None:
    """Tk rootを生成し、牌譜Replay Viewerを起動する。"""
    tk, ttk, messagebox, scrolledtext, filedialog = load_tk()
    root = open_root(tk, title="lisjong-play 牌譜再生")
    _TkReplayApplication(
        root,
        tk=tk,
        ttk=ttk,
        messagebox=messagebox,
        scrolledtext=scrolledtext,
        filedialog=filedialog,
        initial_path=path,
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
        launch_replay_gui(path=args.path)
    except GuiUnavailableError as error:
        writer(f"牌譜Viewerを起動できません: {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
