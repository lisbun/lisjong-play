"""4つのTk画面が共有する、起動処理・配色・小さな部品。

TkinterはGUI起動時だけimportし、CLIやHTML出力の実行をGUI依存から分離する。
"""

import sys
from collections.abc import Callable
from typing import Any

BACKGROUND = "#10201b"
SURFACE = "#18302a"
SURFACE_RAISED = "#234339"
SURFACE_HOVER = "#2e574a"
OUTLINE = "#37614f"
TEXT = "#eef3ee"
TEXT_SUBTLE = "#a9c4b8"
TEXT_DISABLED = "#64817a"
HIGHLIGHT = "#f2c14e"
HIGHLIGHT_HOVER = "#ffd675"
HIGHLIGHT_TEXT = "#2a2110"

_FONT_FAMILIES = (
    "Yu Gothic UI",
    "Meiryo UI",
    "Meiryo",
    "Hiragino Sans",
    "Noto Sans CJK JP",
    "Noto Sans JP",
    "IPAPGothic",
    "IPAGothic",
)
_NAMED_FONTS = ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont")
SIDE_PANEL_WIDTH = 34
# 操作欄の選択肢がすべて入る幅。
_MIN_WIDTH = 1000
_MIN_HEIGHT = 620
_STANDARD_DPI = 96


class GuiUnavailableError(RuntimeError):
    """Tkinterまたはdesktop displayを利用できない場合。"""


def load_tk() -> tuple[Any, Any, Any, Any, Any]:
    """live GUIとReplay Viewerが共有するTk moduleのbootstrap。"""
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, scrolledtext, ttk
    except ImportError as error:
        raise GuiUnavailableError(
            "Tkinterを読み込めません。Tk対応のPython 3.14を使用してください。"
        ) from error
    return tk, ttk, messagebox, scrolledtext, filedialog


def _enable_sharp_rendering() -> None:
    """Windowsの表示倍率で画面全体がぼやけないよう、自前で描くと宣言する。

    対応していないWindowsでは従来どおりの表示になるだけなので、失敗は無視する。
    """
    if sys.platform != "win32":  # pragma: no cover - platform branch
        return
    import ctypes  # pragma: no cover - Windows only

    try:  # pragma: no cover - Windows only
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except AttributeError, OSError:  # pragma: no cover - Windows only
        return


def window_size(
    screen_width: int, screen_height: int, scale: float = 1.0
) -> tuple[int, int]:
    """taskbarや枠の分を残して、画面へ収まる初期windowのsize。

    `scale`は画面の表示倍率。高解像度の画面でも同じ見かけの大きさで開く。
    """
    return (
        min(round(1320 * scale), max(_MIN_WIDTH, screen_width - 60)),
        min(round(860 * scale), max(_MIN_HEIGHT, screen_height - 110)),
    )


def open_root(tk: Any, *, title: str) -> Any:
    """Tk rootを生成する。displayがなければ`GuiUnavailableError`とする。"""
    _enable_sharp_rendering()
    try:
        root = tk.Tk()
    except tk.TclError as error:
        raise GuiUnavailableError(
            "GUI displayを初期化できません。desktop sessionで実行してください。"
        ) from error
    root.title(title)
    scale = max(1.0, root.winfo_fpixels("1i") / _STANDARD_DPI)
    width, height = window_size(
        root.winfo_screenwidth(), root.winfo_screenheight(), scale
    )
    root.geometry(f"{width}x{height}")
    root.minsize(
        min(width, round(_MIN_WIDTH * scale)), min(height, round(_MIN_HEIGHT * scale))
    )
    root.configure(background=BACKGROUND)
    return root


def choose_font_family(available: Any) -> str:
    """日本語を表示できる既知のfontを優先順に選ぶ。"""
    names = set(available)
    for family in _FONT_FAMILIES:
        if family in names:
            return family
    return "TkDefaultFont"


def apply_theme(root: Any, ttk: Any) -> str:
    """配色とfontを揃え、卓の文字に使うfont名を返す。"""
    from tkinter import font as tkfont

    family = choose_font_family(tkfont.families(root))
    if family != "TkDefaultFont":
        for name in _NAMED_FONTS:
            tkfont.nametofont(name, root=root).configure(family=family)
    configure_styles(ttk.Style(root))
    root.option_add("*TCombobox*Listbox.background", SURFACE_RAISED)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", HIGHLIGHT)
    root.option_add("*TCombobox*Listbox.selectForeground", HIGHLIGHT_TEXT)
    return family


def configure_styles(style: Any) -> None:
    """osごとの既定themeに左右されないよう、`clam`を土台に配色を固定する。"""
    style.theme_use("clam")
    style.configure(
        ".",
        background=BACKGROUND,
        foreground=TEXT,
        fieldbackground=SURFACE_RAISED,
        bordercolor=OUTLINE,
        darkcolor=SURFACE,
        lightcolor=SURFACE,
        troughcolor=SURFACE,
        focuscolor=HIGHLIGHT,
        insertcolor=TEXT,
    )
    style.map(".", foreground=[("disabled", TEXT_DISABLED)])
    style.configure("Muted.TLabel", foreground=TEXT_SUBTLE)
    style.configure("Heading.TLabel", foreground=HIGHLIGHT)
    style.configure(
        "TButton", background=SURFACE_RAISED, padding=(12, 5), borderwidth=1, width=0
    )
    style.map(
        "TButton",
        background=[("disabled", SURFACE), ("active", SURFACE_HOVER)],
        bordercolor=[("focus", HIGHLIGHT)],
    )
    style.configure(
        "Primary.TButton",
        background=HIGHLIGHT,
        foreground=HIGHLIGHT_TEXT,
        padding=(14, 5),
    )
    style.map(
        "Primary.TButton",
        background=[("disabled", SURFACE), ("active", HIGHLIGHT_HOVER)],
        foreground=[("disabled", TEXT_DISABLED)],
    )
    style.configure("TCheckbutton", indicatorbackground=SURFACE_RAISED, padding=(4, 3))
    style.map(
        "TCheckbutton",
        background=[("active", BACKGROUND)],
        indicatorbackground=[("selected", HIGHLIGHT)],
        indicatorforeground=[("selected", HIGHLIGHT_TEXT)],
    )
    style.configure("TCombobox", arrowcolor=TEXT, background=SURFACE_RAISED)
    style.map(
        "TCombobox",
        fieldbackground=[("disabled", SURFACE), ("readonly", SURFACE_RAISED)],
        foreground=[("disabled", TEXT_DISABLED), ("readonly", TEXT)],
        selectbackground=[("readonly", SURFACE_RAISED)],
        selectforeground=[("readonly", TEXT)],
    )
    style.map(
        "TEntry",
        fieldbackground=[("disabled", SURFACE)],
        foreground=[("disabled", TEXT_DISABLED)],
    )
    style.configure("Vertical.TScrollbar", background=SURFACE_RAISED, arrowcolor=TEXT)
    style.configure("Horizontal.TScale", background=SURFACE_RAISED)


class TextPanel:
    """読み取り専用の記録欄。過去の行はscrollして読める。"""

    def __init__(self, scrolledtext: Any, parent: Any) -> None:
        self.widget = scrolledtext.ScrolledText(
            parent,
            width=SIDE_PANEL_WIDTH,
            height=4,
            wrap="word",
            state="disabled",
            background=SURFACE,
            foreground=TEXT,
            insertbackground=TEXT,
            selectbackground=HIGHLIGHT,
            selectforeground=HIGHLIGHT_TEXT,
            highlightthickness=0,
            borderwidth=0,
            padx=10,
            pady=8,
            spacing3=3,
            takefocus=0,
            font="TkTextFont",
        )
        # Windowsとmacのscrollbarはosの配色のまま。それ以外では卓に合わせる。
        self.widget.vbar.configure(
            background=SURFACE_RAISED,
            activebackground=SURFACE_HOVER,
            troughcolor=SURFACE,
            borderwidth=0,
            highlightthickness=0,
            relief="flat",
        )

    def append(self, text: str, *, separator: bool = False) -> None:
        widget = self.widget
        widget.configure(state="normal")
        if separator and widget.index("end-1c") != "1.0":
            widget.insert("end", "\n")
        widget.insert("end", text.rstrip() + "\n")
        widget.see("end")
        widget.configure(state="disabled")

    def clear(self) -> None:
        self.widget.configure(state="normal")
        self.widget.delete("1.0", "end")
        self.widget.configure(state="disabled")

    def replace(self, text: str) -> None:
        self.clear()
        self.append(text)
        self.widget.see("1.0")


class TableShell:
    """上段toolbar・中央の卓・右の記録欄・下段操作列という共通の画面構成。"""

    def __init__(
        self, root: Any, *, ttk: Any, scrolledtext: Any, side_title: str
    ) -> None:
        self._root = root
        self._ttk = ttk
        main = ttk.Frame(root)
        self._main = main
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=1)
        main.rowconfigure(1, weight=1)
        self.toolbar = ttk.Frame(main, padding=(10, 6))
        self.toolbar.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.table_area = ttk.Frame(main)
        self.table_area.grid(row=1, column=0, sticky="nsew")
        self.side = ttk.Frame(main, padding=(8, 0, 0, 0))
        self.side.grid(row=1, column=1, sticky="ns")
        self.side.rowconfigure(1, weight=1)
        ttk.Label(self.side, text=side_title, style="Heading.TLabel").grid(
            row=0, column=0, sticky="w", padx=6, pady=(2, 6)
        )
        self.log = TextPanel(scrolledtext, self.side)
        self.log.widget.grid(row=1, column=0, sticky="nsew")
        self.side_visible = True
        self._fullscreen = False

    def add_controls(self) -> Any:
        """卓の下へ、再生操作などを並べる列を足す。"""
        controls = self._ttk.Frame(self._main, padding=(10, 6))
        controls.grid(row=2, column=0, columnspan=2, sticky="ew")
        return controls

    def toggle_side(self) -> None:
        self.side_visible = not self.side_visible
        if self.side_visible:
            self.side.grid()
        else:
            self.side.grid_remove()

    def toggle_fullscreen(self) -> None:
        self._fullscreen = not self._fullscreen
        self._root.attributes("-fullscreen", self._fullscreen)

    def leave_fullscreen(self) -> bool:
        """全画面だったならTrue。通常表示中のEscを別の操作へ使えるようにする。"""
        if not self._fullscreen:
            return False
        self.toggle_fullscreen()
        return True


def bind_shortcuts(
    root: Any, bindings: dict[str, Callable[[], None]], *, blocked: Callable[[], bool]
) -> None:
    """window全体のkey操作。文字入力中や選択欄の操作中は横取りしない。

    英字は、CapsLock中でも同じ操作になるよう大文字でも受け取る。
    """

    def bind(sequence: str, command: Callable[[], None]) -> None:
        def handle(_event: Any) -> str | None:
            if blocked():
                return None
            command()
            return "break"

        root.bind(sequence, handle)
        key = sequence.removeprefix("<Key-").removesuffix(">")
        if len(key) == 1 and key.isalpha():
            root.bind(f"<Key-{key.upper()}>", handle)

    for sequence, command in bindings.items():
        bind(sequence, command)


def typing_in_field(root: Any) -> bool:
    """いまのfocusが、key入力そのものを受け取る部品にあるか。"""
    try:
        focused = root.focus_get()
    except KeyError:
        # comboboxの一覧はtkinterが対応するwidgetを持たないため、focus_getが
        # KeyErrorになる。一覧を操作中とみなす。
        return True
    return focused is not None and focused.winfo_class() in {
        "Entry",
        "TEntry",
        "TCombobox",
        "Listbox",
    }
