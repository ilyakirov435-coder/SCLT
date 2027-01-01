from __future__ import annotations

import ctypes
import sys
import tkinter as tk
import tkinter.font as tkfont

import core

if sys.platform == "win32":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

FONT_CANDIDATES = ("Cascadia Code", "JetBrains Mono", "Consolas", "Courier New")
FONT_SIZE = 9
INDENT = "    "

# Ctrl+<key> -> действие. Ключи в нижнем регистре.
# Учтены: латиница, русские буквы на позициях QWERTY, Tk-keysym'ы Cyrillic_*.
# Ctrl+/- и Ctrl+0 обрабатываются ОТДЕЛЬНЫМИ явными биндами в __init__ (ниже).
CTRL_MAP = {
    # Select All: Ctrl+A (лат.) / Ctrl+Ф (рус.)
    "a": "select_all", "ф": "select_all", "cyrillic_ef": "select_all",
    # Copy: Ctrl+C / Ctrl+С
    "c": "copy", "с": "copy", "cyrillic_es": "copy",
    # Paste: Ctrl+V / Ctrl+М
    "v": "paste", "м": "paste", "cyrillic_em": "paste",
    # Cut: Ctrl+X / Ctrl+Ч
    "x": "cut", "ч": "cut", "cyrillic_che": "cut",
    # Undo: Ctrl+Z / Ctrl+Я
    "z": "undo", "я": "undo", "cyrillic_ya": "undo",
    # Redo: Ctrl+Y / Ctrl+Н
    "y": "redo", "н": "redo", "cyrillic_en": "redo",
}

# Позиционная карта Cyrillic_* → латинская клавиша (на случай нестандартных keysym).
_CYR_TO_EN = {
    "cyrillic_ef": "a",
    "cyrillic_ya": "z",
    "cyrillic_es": "c",
    "cyrillic_em": "v",
    "cyrillic_che": "x",
    "cyrillic_en": "y",
}

MIN_FONT_SIZE = 6
MAX_FONT_SIZE = 72
DEFAULT_MONO_SIZE = 9


def _get_editor_palette(theme: str) -> dict[str, str]:
    """Читает цвета редактора из core.APP_CONFIG['themes'][theme] с безопасным фолбэком."""
    themes = core.APP_CONFIG.get("themes", {})
    t = themes.get(theme) or themes.get("light") or {}
    is_dark = theme == "dark"

    surface = str(t.get("surface_bg", "#1c1c1c" if is_dark else "#ffffff"))
    sidebar = str(t.get("sidebar_bg", "#181818" if is_dark else "#fafafa"))
    return {
        "bg": str(t.get("editor_bg", surface)),
        "fg": str(t.get("editor_fg", "#d4d4d4" if is_dark else "#383a42")),
        "insert": str(t.get("editor_insert", "#f3f4f6" if is_dark else "#1e1e1e")),
        "select": str(t.get("editor_select", t.get("list_select_bg", "#2c3645" if is_dark else "#dbeafe"))),
        "select_fg": str(t.get("editor_select_fg", "#ffffff" if is_dark else "#1e1e1e")),
        "cur_line": str(t.get("cur_line", t.get("btn_hover", "#222222" if is_dark else "#f8f9fa"))),
        "err_bg": str(t.get("err_bg", "#381c20" if is_dark else "#ffeef0")),
        "gutter_bg": str(t.get("gutter_bg", surface)),
        "gutter_fg": str(t.get("gutter_fg", t.get("text_muted", "#555555" if is_dark else "#b8bcc4"))),
        "gutter_active": str(t.get("gutter_active", t.get("text_primary", "#9ca3af" if is_dark else "#6b7280"))),
        "scroll_track": str(t.get("scroll_track", surface)),
        "scroll_thumb": str(t.get("scroll_thumb", "#333333" if is_dark else "#e2e4e9")),
        "scroll_hover": str(t.get("scroll_hover", "#4b4b4b" if is_dark else "#c5c9d2")),
        "sidebar_bg": sidebar,
    }


def _get_configured_mono_size(fallback: int = FONT_SIZE) -> int:
    """Возвращает актуальный MONO_FONT_SIZE из core.APP_CONFIG."""
    try:
        cfg = getattr(core, "APP_CONFIG", None)
        if isinstance(cfg, dict) and "MONO_FONT_SIZE" in cfg:
            return int(cfg["MONO_FONT_SIZE"])
    except (TypeError, ValueError):
        pass
    return fallback


def _set_configured_mono_size(size: int) -> int:
    """Сохраняет MONO_FONT_SIZE в core.APP_CONFIG (с ограничением диапазона)."""
    size = max(MIN_FONT_SIZE, min(MAX_FONT_SIZE, int(size)))
    try:
        if isinstance(getattr(core, "APP_CONFIG", None), dict):
            core.APP_CONFIG["MONO_FONT_SIZE"] = size
    except Exception:
        pass
    return size


class SlimScrollbar(tk.Canvas):
    def __init__(self, master, orient: str = "vertical", command=None, thickness: int = 7) -> None:
        self._orient = orient
        self._command = command
        self._first = 0.0
        self._last = 1.0
        self._dragging = False
        self._drag_offset = 0.0
        self._hover = False
        pal = _get_editor_palette("light")
        self._thumb_color = pal["scroll_thumb"]
        self._hover_color = pal["scroll_hover"]
        kw = {"width": thickness} if orient == "vertical" else {"height": thickness}
        super().__init__(
            master,
            bg=pal["scroll_track"],
            highlightthickness=0,
            bd=0,
            **kw,
        )
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)

    def apply_colors(self, track: str, thumb: str, hover: str) -> None:
        self._thumb_color = thumb
        self._hover_color = hover
        self.configure(bg=track)
        self._draw()

    def set(self, first: str | float, last: str | float) -> None:
        self._first = float(first)
        self._last = float(last)
        self._draw()

    def _thumb_coords(self):
        w = self.winfo_width()
        h = self.winfo_height()
        pad = 2
        if self._orient == "vertical":
            span = max(1, h - pad * 2)
            t_len = max(24, int(span * (self._last - self._first)))
            if t_len >= span:
                return None
            max_pos = span - t_len
            frac = self._first / max(1e-9, 1.0 - (self._last - self._first))
            y1 = pad + int(max_pos * min(1.0, max(0.0, frac)))
            return (2, y1, w - 2, y1 + t_len)
        else:
            span = max(1, w - pad * 2)
            t_len = max(24, int(span * (self._last - self._first)))
            if t_len >= span:
                return None
            max_pos = span - t_len
            frac = self._first / max(1e-9, 1.0 - (self._last - self._first))
            x1 = pad + int(max_pos * min(1.0, max(0.0, frac)))
            return (x1, 2, x1 + t_len, h - 2)

    def _draw(self) -> None:
        self.delete("all")
        coords = self._thumb_coords()
        if coords is None:
            return
        x1, y1, x2, y2 = coords
        color = self._hover_color if (self._hover or self._dragging) else self._thumb_color
        self.create_rectangle(x1, y1, x2, y2, fill=color, outline="")

    def _on_enter(self, _e) -> None:
        self._hover = True
        self._draw()

    def _on_leave(self, _e) -> None:
        self._hover = False
        self._draw()

    def _on_press(self, event) -> None:
        coords = self._thumb_coords()
        if coords is None or self._command is None:
            return
        x1, y1, x2, y2 = coords
        if self._orient == "vertical":
            if y1 <= event.y <= y2:
                self._dragging = True
                self._drag_offset = event.y - y1
            else:
                self._command("moveto", max(0.0, min(1.0, event.y / max(1, self.winfo_height()))))
        else:
            if x1 <= event.x <= x2:
                self._dragging = True
                self._drag_offset = event.x - x1
            else:
                self._command("moveto", max(0.0, min(1.0, event.x / max(1, self.winfo_width()))))
        self._draw()

    def _on_drag(self, event) -> None:
        if not self._dragging or self._command is None:
            return
        coords = self._thumb_coords()
        if coords is None:
            return
        x1, y1, x2, y2 = coords
        if self._orient == "vertical":
            span = max(1, self.winfo_height() - 4 - (y2 - y1))
            pos = max(0, min(span, event.y - 2 - self._drag_offset))
            frac = (pos / span) * (1.0 - (self._last - self._first))
        else:
            span = max(1, self.winfo_width() - 4 - (x2 - x1))
            pos = max(0, min(span, event.x - 2 - self._drag_offset))
            frac = (pos / span) * (1.0 - (self._last - self._first))
        self._command("moveto", max(0.0, min(1.0, frac)))

    def _on_release(self, _e) -> None:
        self._dragging = False
        self._draw()


def pick_mono_font(size: int | None = None) -> tkfont.Font:
    target_size = size if size is not None else _get_configured_mono_size(FONT_SIZE)
    available = {f.lower(): f for f in tkfont.families()}
    for name in FONT_CANDIDATES:
        if name.lower() in available:
            return tkfont.Font(family=available[name.lower()], size=target_size)
    return tkfont.Font(family="Courier New", size=target_size)


class CodeEditor(tk.Frame):
    def __init__(self, master, theme: str = "light", font: tkfont.Font | None = None) -> None:
        self._theme_name = theme
        t = _get_editor_palette(theme)
        super().__init__(master, bg=t["bg"])
        self._custom_font = font is not None
        self.font = font if font is not None else pick_mono_font(_get_configured_mono_size(FONT_SIZE))
        self._gutter = tk.Canvas(self, width=48, bg=t["gutter_bg"], highlightthickness=0, bd=0)
        self.text = tk.Text(
            self,
            bg=t["bg"],
            fg=t["fg"],
            insertbackground=t["insert"],
            insertwidth=2,
            selectbackground=t["select"],
            selectforeground=t["select_fg"],
            inactiveselectbackground=t["select"],
            font=self.font,
            spacing1=3,
            spacing3=3,
            undo=True,
            maxundo=-1,
            autoseparators=True,
            wrap="none",
            relief="flat",
            padx=10,
            pady=14,
            borderwidth=0,
            highlightthickness=0,
            tabs=(self.font.measure(INDENT),),
        )
        self._ys = SlimScrollbar(self, orient="vertical", command=self._on_yscroll, thickness=7)
        self._xs = SlimScrollbar(self, orient="horizontal", command=self.text.xview, thickness=7)
        self.text.configure(yscrollcommand=self._on_text_yview, xscrollcommand=self._xs.set)
        self._gutter.grid(row=0, column=0, sticky="ns")
        self.text.grid(row=0, column=1, sticky="nsew")
        self._ys.grid(row=0, column=2, sticky="ns")
        self._xs.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)

        self.text.tag_configure("cur_line", background=t["cur_line"])
        self.text.tag_configure("err_line", background=t["err_bg"])
        self.text.tag_lower("cur_line")

        self._dirty = False
        self._listener = None
        self._font_listener = None
        self.text.bind("<Tab>", self._on_tab)
        self.text.bind("<Shift-Tab>", self._on_shift_tab)
        self.text.bind("<ISO_Left_Tab>", self._on_shift_tab)
        self.text.bind("<Return>", self._on_return)
        self.text.bind("<BackSpace>", self._on_backspace)
        self.text.bind("<Control-KeyPress>", self._on_ctrl)
        # Явные бинды Ctrl+/- (латинская раскладка) — надёжнее, чем общий <Control-KeyPress>.
        self.text.bind("<Control-equal>", self._on_font_inc)
        self.text.bind("<Control-plus>", self._on_font_inc)
        self.text.bind("<Control-KP_Add>", self._on_font_inc)
        self.text.bind("<Control-minus>", self._on_font_dec)
        self.text.bind("<Control-KP_Subtract>", self._on_font_dec)
        self.text.bind("<Control-Key-0>", self._on_font_reset)
        self.text.bind("<Control-KP_0>", self._on_font_reset)
        self.text.bind("<<Modified>>", self._on_modified)
        self.text.bind("<KeyRelease>", self._on_cursor_move)
        self.text.bind("<ButtonRelease-1>", self._on_cursor_move)
        self.text.bind("<FocusIn>", self._on_cursor_move)
        self.text.bind("<Configure>", lambda _e: self._redraw_gutter())
        self.text.bind("<MouseWheel>", lambda _e: self.after_idle(self._redraw_gutter))
        self.apply_theme(theme)
        self.after_idle(self._on_cursor_move)

    # --- публичное API ---

    def set_font_listener(self, fn) -> None:
        """Регистрирует колбэк fn(new_size), вызываемый при Ctrl+/-."""
        self._font_listener = fn

    def apply_font_size(self, size: int | None = None) -> None:
        """Обновляет размер шрифта редактора и ширину табуляции."""
        target_size = size if size is not None else _get_configured_mono_size(FONT_SIZE)
        target_size = max(MIN_FONT_SIZE, min(MAX_FONT_SIZE, int(target_size)))
        try:
            if int(self.font.cget("size")) != target_size:
                self.font.configure(size=target_size)
                self.text.configure(tabs=(self.font.measure(INDENT),))
                self._redraw_gutter()
        except Exception:
            pass

    def apply_theme(self, theme: str) -> None:
        self._theme_name = theme
        t = _get_editor_palette(theme)
        if not self._custom_font:
            self.apply_font_size()
        self.configure(bg=t["bg"])
        self._gutter.configure(bg=t["gutter_bg"])
        self.text.configure(
            bg=t["bg"],
            fg=t["fg"],
            insertbackground=t["insert"],
            selectbackground=t["select"],
            selectforeground=t["select_fg"],
            inactiveselectbackground=t["select"],
        )
        self.text.tag_configure("cur_line", background=t["cur_line"])
        self.text.tag_configure("err_line", background=t["err_bg"])
        self._ys.apply_colors(t["scroll_track"], t["scroll_thumb"], t["scroll_hover"])
        self._xs.apply_colors(t["scroll_track"], t["scroll_thumb"], t["scroll_hover"])
        self._redraw_gutter()

    def _on_yscroll(self, *args) -> None:
        self.text.yview(*args)
        self._redraw_gutter()

    def _on_text_yview(self, first: str, last: str) -> None:
        self._ys.set(first, last)
        self._redraw_gutter()

    def _highlight_current_line(self) -> None:
        self.text.tag_remove("cur_line", "1.0", "end")
        if not self.text.tag_ranges("sel"):
            self.text.tag_add("cur_line", "insert linestart", "insert lineend+1c")

    def _redraw_gutter(self) -> None:
        self._gutter.delete("all")
        t = _get_editor_palette(self._theme_name)
        width = self._gutter.winfo_width()
        cur_line = self.text.index("insert").split(".")[0]
        i = self.text.index("@0,0")
        while True:
            dline = self.text.dlineinfo(i)
            if dline is None:
                break
            y = dline[1] + 3
            linenum = str(i).split(".")[0]
            is_cur = linenum == cur_line
            self._gutter.create_text(
                width - 10,
                y,
                anchor="ne",
                text=linenum,
                font=self.font,
                fill=t["gutter_active"] if is_cur else t["gutter_fg"],
            )
            i = self.text.index(f"{i}+1line")
        total_lines = int(self.text.index("end-1c").split(".")[0])
        digits = max(2, len(str(total_lines)))
        needed_w = self.font.measure("9" * digits) + 26
        if needed_w != width:
            self._gutter.configure(width=needed_w)

    def _on_cursor_move(self, _event=None) -> None:
        self._highlight_current_line()
        self._redraw_gutter()
        self._notify()

    def get_cursor_pos(self) -> tuple[str, str]:
        pos = self.text.index("insert")
        line, col = pos.split(".")
        return line, col

    def set_listener(self, fn) -> None:
        self._listener = fn

    def is_dirty(self) -> bool:
        return self._dirty

    def mark_clean(self) -> None:
        self._dirty = False
        self.text.edit_modified(False)

    def get_text(self) -> str:
        return self.text.get("1.0", "end-1c")

    def set_text(self, content: str) -> None:
        self.text.delete("1.0", "end")
        self.text.insert("1.0", content)
        self.text.mark_set("insert", "1.0")
        self.text.see("1.0")
        self.text.edit_reset()
        self.text.edit_modified(False)
        self._dirty = False
        self.clear_error()
        self._on_cursor_move()

    def show_error(self, line: int) -> None:
        self.clear_error()
        try:
            self.text.tag_add("err_line", f"{line}.0", f"{line}.end+1c")
            self.text.see(f"{line}.0")
            self._redraw_gutter()
        except tk.TclError:
            pass

    def clear_error(self) -> None:
        self.text.tag_remove("err_line", "1.0", "end")

    def focus_text(self) -> None:
        self.text.focus_set()

    def _notify(self) -> None:
        if self._listener is not None:
            self._listener()

    def _on_modified(self, _event) -> None:
        if self.text.edit_modified():
            self.text.edit_modified(False)
            self._dirty = True
            self.clear_error()
            self._on_cursor_move()

    def _delete_selection(self) -> None:
        try:
            self.text.delete("sel.first", "sel.last")
        except tk.TclError:
            pass

    def _on_tab(self, _event):
        try:
            if self.text.tag_ranges("sel"):
                start = int(self.text.index("sel.first").split(".")[0])
                end_idx = self.text.index("sel.last")
                end = int(end_idx.split(".")[0])
                if end_idx.endswith(".0") and end > start:
                    end -= 1
                for ln in range(start, end + 1):
                    self.text.insert(f"{ln}.0", INDENT)
                self._on_cursor_move()
                return "break"
        except tk.TclError:
            pass
        self._delete_selection()
        self.text.insert("insert", INDENT)
        self.text.see("insert")
        self._on_cursor_move()
        return "break"

    def _on_shift_tab(self, _event):
        try:
            if self.text.tag_ranges("sel"):
                start = int(self.text.index("sel.first").split(".")[0])
                end_idx = self.text.index("sel.last")
                end = int(end_idx.split(".")[0])
                if end_idx.endswith(".0") and end > start:
                    end -= 1
                lines = range(start, end + 1)
            else:
                lines = [int(self.text.index("insert").split(".")[0])]
            for ln in lines:
                line_text = self.text.get(f"{ln}.0", f"{ln}.4")
                spaces = len(line_text) - len(line_text.lstrip(" "))
                if spaces > 0:
                    self.text.delete(f"{ln}.0", f"{ln}.{spaces}")
            self._on_cursor_move()
        except tk.TclError:
            pass
        return "break"

    def _on_return(self, _event):
        line = self.text.get("insert linestart", "insert")
        spaces = len(line) - len(line.lstrip(" "))
        if line.rstrip().endswith((":", "{")):
            spaces += 4
        self._delete_selection()
        self.text.insert("insert", "\n" + " " * spaces)
        self.text.see("insert")
        self._on_cursor_move()
        return "break"

    def _on_backspace(self, _event):
        try:
            if self.text.tag_ranges("sel"):
                return None
        except tk.TclError:
            pass
        before = self.text.get("insert linestart", "insert")
        if before and before.strip() == "" and len(before) % 4 == 0:
            self.text.delete("insert-4c", "insert")
            self._on_cursor_move()
            return "break"
        return None

    def _change_font_size(self, delta: int) -> None:
        """Меняет размер шрифта на delta. Синхронизирует APP_CONFIG и оповещает слушателей."""
        cur = _get_configured_mono_size(FONT_SIZE)
        new_size = _set_configured_mono_size(cur + delta)
        if new_size == cur:
            return
        self.apply_font_size(new_size)
        if self._font_listener is not None:
            try:
                self._font_listener(new_size)
            except Exception:
                pass
        else:
            try:
                top = self.winfo_toplevel()
                handler = getattr(top, "_apply_font_size_global", None)
                if callable(handler):
                    handler(new_size)
            except Exception:
                pass

    def _reset_font_size(self) -> None:
        cur = _get_configured_mono_size(FONT_SIZE)
        new_size = _set_configured_mono_size(DEFAULT_MONO_SIZE)
        if new_size == cur:
            return
        self.apply_font_size(new_size)
        if self._font_listener is not None:
            try:
                self._font_listener(new_size)
            except Exception:
                pass

    # --- Явные обработчики Ctrl+/- (латинская раскладка) ---

    def _on_font_inc(self, _event):
        self._change_font_size(+1)
        self._on_cursor_move()
        return "break"

    def _on_font_dec(self, _event):
        self._change_font_size(-1)
        self._on_cursor_move()
        return "break"

    def _on_font_reset(self, _event):
        self._reset_font_size()
        self._on_cursor_move()
        return "break"

    # --- Общий обработчик Ctrl+<key> (копирование/выделение/отмена) ---

    def _on_ctrl(self, event):
        keysym = (event.keysym or "").lower()
        action = CTRL_MAP.get(keysym)

        # Fallback 1: по символу (иногда Tk для русской раскладки отдаёт букву в char).
        if action is None:
            ch = (event.char or "").lower()
            if ch:
                action = CTRL_MAP.get(ch)

        # Fallback 2: позиционная карта Cyrillic_* → латинская клавиша.
        if action is None:
            en = _CYR_TO_EN.get(keysym)
            if en:
                action = CTRL_MAP.get(en)

        if action is None:
            return None

        if action == "select_all":
            try:
                self.text.tag_remove("sel", "1.0", "end")
                self.text.tag_add("sel", "1.0", "end-1c")
                self.text.mark_set("insert", "end-1c")
            except tk.TclError:
                pass
        elif action == "undo":
            try:
                self.text.edit_undo()
            except tk.TclError:
                pass
        elif action == "redo":
            try:
                self.text.edit_redo()
            except tk.TclError:
                pass
        elif action == "copy":
            try:
                sel = self.text.get("sel.first", "sel.last")
                self.clipboard_clear()
                self.clipboard_append(sel)
            except tk.TclError:
                pass
        elif action == "paste":
            try:
                text = self.clipboard_get()
                self._delete_selection()
                self.text.insert("insert", text)
                self.text.see("insert")
            except tk.TclError:
                pass
        elif action == "cut":
            try:
                sel = self.text.get("sel.first", "sel.last")
                self.clipboard_clear()
                self.clipboard_append(sel)
                self.text.delete("sel.first", "sel.last")
            except tk.TclError:
                pass

        self._on_cursor_move()
        return "break"