from __future__ import annotations

import ctypes
import sys
import tkinter as tk

import core
from .editor import pick_mono_font

# =====================================================================
# ТЕМАТИЧЕСКИЕ ПАЛИТРЫ ЦВЕТОВ
# =====================================================================
APP_THEMES: dict[str, dict[str, str | int]] = {
    "light": {
        "toolbar_bg": "#ffffff",
        "surface_bg": "#ffffff",
        "sidebar_bg": "#fafafa",
        "console_bg": "#f6f6f6",
        "border": "#eeeeee",
        "text_primary": "#374151",
        "text_muted": "#9ca3af",
        "btn_hover": "#f3f4f6",
        "btn_active": "#e5e7eb",
        "list_select_bg": "#eff6ff",
        "list_select_fg": "#2563eb",
        "scroll_thumb": "#e2e4e9",
        "scroll_hover": "#c5c9d2",
        "prompt_err": "#ec4899",
        "prompt_ok": "#10b981",
        "prompt_info": "#6366f1",
        "console_fg": "#4b5563",
        "anim_line_bg": "#e0f2fe",
        "titlebar_color": 0x00FFFFFF,
        "border_color": 0x00FFFFFF,
        "titlebar_text": 0x00374151,
    },
    "dark": {
        "toolbar_bg": "#1c1c1c",
        "surface_bg": "#1c1c1c",
        "sidebar_bg": "#181818",
        "console_bg": "#242424",
        "border": "#2a2a2a",
        "text_primary": "#b4b4b4",
        "text_muted": "#737373",
        "btn_hover": "#282828",
        "btn_active": "#323232",
        "list_select_bg": "#262f3d",
        "list_select_fg": "#60a5fa",
        "scroll_thumb": "#333333",
        "scroll_hover": "#4b4b4b",
        "prompt_err": "#f43f5e",
        "prompt_ok": "#34d399",
        "prompt_info": "#818cf8",
        "console_fg": "#d4d4d4",
        "anim_line_bg": "#1e3a5f",
        "titlebar_color": 0x001C1C1C,
        "border_color": 0x001C1C1C,
        "titlebar_text": 0x00B4B4B4,
    },
}

# =====================================================================
# ШРИФТЫ ПРИЛОЖЕНИЯ (С ОТЛОЖЕННОЙ ИНИЦИАЛИЗАЦИЕЙ MONO ПОСЛЕ tk.Tk())
# =====================================================================
UI_FONT_FAMILY = "Segoe UI"
UI_FONT_SIZE = 9
UI_SMALL_FONT_SIZE = 8
MONO_FONT_SIZE = 10


class _LazyFonts(dict):
    """Словарь шрифтов: 'mono' вычисляется при первом обращении после создания tk.Tk()."""

    def __getitem__(self, key: str):
        if key == "mono" and super().get("mono") is None:
            try:
                mono = pick_mono_font(MONO_FONT_SIZE)
                if tk._default_root is not None:
                    super().__setitem__("mono", mono)
                return mono
            except RuntimeError:
                return ("Consolas", MONO_FONT_SIZE)
        return super().__getitem__(key)

    def get(self, key: str, default=None):
        if key == "mono":
            return self["mono"]
        return super().get(key, default)


FONTS = _LazyFonts(
    {
        "ui": (UI_FONT_FAMILY, UI_FONT_SIZE),
        "ui_bold": (UI_FONT_FAMILY, UI_FONT_SIZE, "bold"),
        "ui_small": (UI_FONT_FAMILY, UI_SMALL_FONT_SIZE),
        "ui_small_bold": (UI_FONT_FAMILY, UI_SMALL_FONT_SIZE, "bold"),
        "mono": None,
    }
)

# =====================================================================
# ГОРЯЧИЕ КЛАВИШИ (EN / RU)
# =====================================================================
SAVE_KEYS = {"s", "ы"}
NEW_KEYS = {"n", "т"}
RUN_KEYS = {"r", "к"}
SIDEBAR_KEYS = {"b", "и"}


# =====================================================================
# БАЗОВЫЕ УТИЛИТЫ ОКНА И СИСТЕМЫ
# =====================================================================
def ensure_runtime_sys_path() -> None:
    app_dir_str = str(core.get_app_dir())
    if app_dir_str not in sys.path:
        sys.path.insert(0, app_dir_str)


ensure_runtime_sys_path()


def setup_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def apply_window_icon(win: tk.Misc) -> None:
    try:
        for base in (core.get_app_dir(), core.get_bundle_dir()):
            ico = base / "icon.ico"
            if ico.exists():
                win.iconbitmap(default=str(ico))
                return
    except Exception:
        pass


def center_over_parent(win: tk.Toplevel, parent: tk.Misc, width: int, height: int) -> None:
    win.update_idletasks()
    parent.update_idletasks()
    px = parent.winfo_rootx()
    py = parent.winfo_rooty()
    pw = parent.winfo_width()
    ph = parent.winfo_height()
    if pw <= 1 or ph <= 1:
        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()
        x = max(0, (sw - width) // 2)
        y = max(0, (sh - height) // 2)
    else:
        x = max(0, px + (pw - width) // 2)
        y = max(0, py + (ph - height) // 2)
    win.geometry(f"{width}x{height}+{x}+{y}")


def apply_windows_titlebar(win: tk.Misc, theme: str) -> None:
    if sys.platform != "win32":
        return
    try:
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        if not hwnd:
            hwnd = win.winfo_id()
        dwmapi = ctypes.windll.dwmapi

        is_dark = ctypes.c_int(1 if theme == "dark" else 0)
        for attr in (20, 19):
            dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd),
                ctypes.c_uint(attr),
                ctypes.byref(is_dark),
                ctypes.sizeof(is_dark),
            )

        caption_color = ctypes.c_uint(int(APP_THEMES[theme]["titlebar_color"]))
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(35),
            ctypes.byref(caption_color),
            ctypes.sizeof(caption_color),
        )

        border_color = ctypes.c_uint(int(APP_THEMES[theme]["border_color"]))
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(34),
            ctypes.byref(border_color),
            ctypes.sizeof(border_color),
        )

        text_color = ctypes.c_uint(int(APP_THEMES[theme]["titlebar_text"]))
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(36),
            ctypes.byref(text_color),
            ctypes.sizeof(text_color),
        )

        ctypes.windll.user32.RedrawWindow(
            ctypes.c_void_p(hwnd),
            None,
            None,
            0x0001 | 0x0004 | 0x0080,
        )
    except Exception:
        pass


# =====================================================================
# ОБЩИЕ UI-ВИДЖЕТЫ (КНОПКИ И ВСПЛЫВАЮЩИЕ МЕНЮ)
# =====================================================================
class MinimalButton(tk.Label):
    def __init__(
        self,
        master: tk.Misc,
        text: str,
        command,
        font=FONTS["ui"],
        anchor: str = "center",
        padx: int = 8,
        pady: int = 4,
    ) -> None:
        self._cmd = command
        self._bg = str(APP_THEMES["light"]["toolbar_bg"])
        self._fg = str(APP_THEMES["light"]["text_muted"])
        self._hover_fg = str(APP_THEMES["light"]["text_primary"])
        self._hover_bg = str(APP_THEMES["light"]["btn_hover"])
        self._active_bg = str(APP_THEMES["light"]["btn_active"])
        super().__init__(
            master,
            text=text,
            bg=self._bg,
            fg=self._fg,
            font=font,
            anchor=anchor,
            padx=padx,
            pady=pady,
            cursor="hand2",
        )
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", lambda _e: self.configure(bg=self._active_bg))
        self.bind("<ButtonRelease-1>", self._on_click)

    def apply_colors(self, bg: str, fg: str, hover_fg: str, hover_bg: str, active_bg: str) -> None:
        self._bg = bg
        self._fg = fg
        self._hover_fg = hover_fg
        self._hover_bg = hover_bg
        self._active_bg = active_bg
        self.configure(bg=bg, fg=fg)

    def _on_enter(self, _e) -> None:
        self.configure(bg=self._hover_bg, fg=self._hover_fg)

    def _on_leave(self, _e) -> None:
        self.configure(bg=self._bg, fg=self._fg)

    def _on_click(self, _e) -> None:
        self.configure(bg=self._hover_bg, fg=self._hover_fg)
        if self._cmd:
            self._cmd()


class BorderlessPopup(tk.Toplevel):
    """Выпадающее меню без системной белой рамки Win32."""

    def __init__(
        self,
        master: tk.Misc,
        items: list[tuple[str | None, object]],
        theme: str = "light",
        font=FONTS["ui"],
        min_width: int = 120,
    ) -> None:
        super().__init__(master)
        self.overrideredirect(True)
        self.transient(master.winfo_toplevel())
        t = APP_THEMES[theme]

        self.configure(bg=str(t["border"]), bd=0, highlightthickness=0)
        container = tk.Frame(self, bg=str(t["sidebar_bg"]), bd=0, highlightthickness=0)
        container.pack(fill="both", expand=True, padx=1, pady=1)

        for label, cmd in items:
            if label is None:
                sep = tk.Frame(container, height=1, bg=str(t["border"]), bd=0, highlightthickness=0)
                sep.pack(fill="x", padx=6, pady=3)
                continue

            enabled = cmd is not None
            fg_col = str(t["text_primary"] if enabled else t["text_muted"])
            row = tk.Label(
                container,
                text=label,
                bg=str(t["sidebar_bg"]),
                fg=fg_col,
                font=font,
                anchor="w",
                padx=12,
                pady=5,
                cursor="hand2" if enabled else "arrow",
            )
            row.pack(fill="x")
            if enabled:
                row.bind(
                    "<Enter>",
                    lambda _e, r=row: r.configure(
                        bg=str(t["list_select_bg"]), fg=str(t["list_select_fg"])
                    ),
                )
                row.bind(
                    "<Leave>",
                    lambda _e, r=row: r.configure(
                        bg=str(t["sidebar_bg"]), fg=str(t["text_primary"])
                    ),
                )
                row.bind("<ButtonRelease-1>", lambda _e, c=cmd: self._invoke(c))

        self.update_idletasks()
        req_w = max(min_width, container.winfo_reqwidth() + 2)
        req_h = container.winfo_reqheight() + 2
        self.geometry(f"{req_w}x{req_h}")

        self.bind("<FocusOut>", lambda _e: self.close())
        self.bind("<Escape>", lambda _e: self.close())

    def show_at(self, x: int, y: int) -> None:
        self.update_idletasks()
        w = self.winfo_reqwidth()
        h = self.winfo_reqheight()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        if x + w > sw - 4:
            x = max(4, sw - w - 4)
        if y + h > sh - 4:
            y = max(4, y - h)
        self.geometry(f"+{x}+{y}")
        self.deiconify()
        self.lift()
        self.focus_force()

    def _invoke(self, cmd) -> None:
        self.close()
        if callable(cmd):
            cmd()

    def close(self) -> None:
        try:
            if self.winfo_exists():
                self.destroy()
        except tk.TclError:
            pass


# =====================================================================
# СВЯЗУЮЩИЕ ССЫЛКИ НА МОДУЛИ РЕДАКТОРА И АНАЛИЗА
# =====================================================================
from .analysis import AnalysisWindow  # noqa: E402
from .red import SCLTApp, SettingsWindow  # noqa: E402

__all__ = [
    "APP_THEMES",
    "FONTS",
    "UI_FONT_FAMILY",
    "UI_FONT_SIZE",
    "UI_SMALL_FONT_SIZE",
    "MONO_FONT_SIZE",
    "SAVE_KEYS",
    "NEW_KEYS",
    "RUN_KEYS",
    "SIDEBAR_KEYS",
    "ensure_runtime_sys_path",
    "setup_dpi_awareness",
    "apply_window_icon",
    "center_over_parent",
    "apply_windows_titlebar",
    "MinimalButton",
    "BorderlessPopup",
    "AnalysisWindow",
    "SettingsWindow",
    "SCLTApp",
]