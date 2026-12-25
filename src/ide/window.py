from __future__ import annotations

import ctypes
import importlib
from pathlib import Path
import re
import shutil
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog

import core
from .editor import CodeEditor, SlimScrollbar, pick_mono_font

APP_THEMES = {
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

SAVE_KEYS = {"s", "ы"}
NEW_KEYS = {"n", "т"}


def _dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _apply_window_icon(win: tk.Misc) -> None:
    try:
        for base in (core.get_bundle_dir(), core.get_app_dir()):
            ico = base / "icon.ico"
            if ico.exists():
                win.iconbitmap(default=str(ico))
                return
    except Exception:
        pass


def _apply_windows_titlebar(win: tk.Misc, theme: str) -> None:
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

        caption_color = ctypes.c_uint(APP_THEMES[theme]["titlebar_color"])
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(35),  # DWMWA_CAPTION_COLOR
            ctypes.byref(caption_color),
            ctypes.sizeof(caption_color),
        )

        border_color = ctypes.c_uint(APP_THEMES[theme]["border_color"])
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(34),  # DWMWA_BORDER_COLOR
            ctypes.byref(border_color),
            ctypes.sizeof(border_color),
        )

        text_color = ctypes.c_uint(APP_THEMES[theme]["titlebar_text"])
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(36),  # DWMWA_TEXT_COLOR
            ctypes.byref(text_color),
            ctypes.sizeof(text_color),
        )

        ctypes.windll.user32.RedrawWindow(
            ctypes.c_void_p(hwnd),
            None,
            None,
            0x0001 | 0x0004 | 0x0080,  # RDW_INVALIDATE | RDW_ERASE | RDW_ALLCHILDREN
        )
    except Exception:
        pass


def _extract_error_line(err_msg: str) -> int | None:
    m = re.search(r"(?:[Сс]трок[ае]|[Ll]ine)\s+(\d+)", err_msg)
    if m:
        return int(m.group(1))
    return None


def _load_ide_config() -> tuple[dict[str, str], str]:
    langs: dict[str, str] = {}
    ui_lang = "eng"
    candidates = [
        Path(__file__).resolve().parent / "config.txt",
        core.get_app_dir() / "ide" / "config.txt",
        core.get_bundle_dir() / "ide" / "config.txt",
    ]
    for cfg_path in candidates:
        if cfg_path.is_file():
            try:
                for raw in cfg_path.read_text(encoding="utf-8").splitlines():
                    line = raw.strip()
                    if not line or line.startswith(("#", "//")):
                        continue
                    if line.upper().startswith("LANG:"):
                        val = line.split(":", 1)[1].strip().lower()
                        if val in ("ru", "rus", "russian"):
                            ui_lang = "ru"
                        else:
                            ui_lang = "eng"
                        continue
                    if "=" in line:
                        lang_name, gen_name = line.split("=", 1)
                        lang_name = lang_name.strip()
                        gen_name = gen_name.strip()
                        if lang_name and gen_name:
                            langs[lang_name] = gen_name
                if langs:
                    return langs, ui_lang
            except OSError:
                pass
    return {"cpp": "genCpp"}, ui_lang


def _clean_pkg_name(gen_module: str) -> str:
    pkg = gen_module.strip()
    if pkg.endswith(".py"):
        pkg = pkg[:-3]
    return pkg or "genCpp"


def _load_lang_subpackage(gen_module: str, role: str):
    pkg = _clean_pkg_name(gen_module)
    for mod_path in (f"langs.{pkg}.{role}", f"langs.{pkg}"):
        try:
            return importlib.import_module(mod_path)
        except ImportError:
            continue
    raise ImportError(f"Module '{role}' not found in package 'langs.{pkg}'.")


def _create_syntax_highlighter(gen_module: str, text_widget: tk.Text, theme: str):
    pkg = _clean_pkg_name(gen_module)
    for mod_path in (f"langs.{pkg}.highlighter", f"langs.{pkg}", "ide.highlighter"):
        try:
            mod = importlib.import_module(mod_path)
            cls = getattr(mod, "SyntaxHighlighter", None)
            if cls is not None:
                return cls(text_widget, theme=theme)
        except ImportError:
            continue
    raise ImportError(f"SyntaxHighlighter not found in 'langs.{pkg}'.")


def _get_prompt_text(gen_module: str, ui_lang: str, kind: str) -> str:
    pkg = _clean_pkg_name(gen_module)
    list_name = "COMPILE_PROMPTS" if kind == "comp" else "DECOMPILE_PROMPTS"
    idx = 1 if ui_lang == "ru" else 0
    for mod_path in (f"langs.{pkg}.prompts", f"langs.{pkg}"):
        try:
            mod = importlib.import_module(mod_path)
            prompts = getattr(mod, list_name, None)
            if isinstance(prompts, (list, tuple)) and len(prompts) > idx:
                return str(prompts[idx])
            if isinstance(prompts, (list, tuple)) and len(prompts) > 0:
                return str(prompts[0])
        except ImportError:
            continue
    raise ImportError(f"{list_name} not found in 'langs.{pkg}'.")


class MinimalButton(tk.Label):
    def __init__(self, master, text: str, command, font=("Segoe UI", 9)) -> None:
        self._cmd = command
        self._bg = APP_THEMES["light"]["toolbar_bg"]
        self._fg = APP_THEMES["light"]["text_muted"]
        self._hover_fg = APP_THEMES["light"]["text_primary"]
        self._hover_bg = APP_THEMES["light"]["btn_hover"]
        self._active_bg = APP_THEMES["light"]["btn_active"]
        super().__init__(
            master,
            text=text,
            bg=self._bg,
            fg=self._fg,
            font=font,
            padx=8,
            pady=4,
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


class AnalysisWindow(tk.Toplevel):
    def __init__(
        self,
        master: tk.Tk,
        theme: str = "light",
        gen_module: str = "genCpp",
        ui_lang: str = "eng",
    ) -> None:
        super().__init__(master)
        self._theme = theme
        self._gen_module = gen_module
        self._ui_lang = ui_lang
        self.title("SCLT — Analysis")
        self.geometry("1160x740")
        self.minsize(840, 520)
        self.transient(master)
        _apply_window_icon(self)

        ui_font = ("Segoe UI", 9)
        mono_font = pick_mono_font(10)
        self._buttons: list[MinimalButton] = []

        self.toolbar = tk.Frame(self, height=38)
        self.toolbar.pack(side="top", fill="x")

        btn_run = MinimalButton(self.toolbar, "Run", self._run_inspector, font=("Segoe UI", 9, "bold"))
        btn_run.pack(side="left", padx=(12, 4), pady=6)
        self._buttons.append(btn_run)

        btn_clear = MinimalButton(self.toolbar, "Clear", self._clear_log, font=ui_font)
        btn_clear.pack(side="left", padx=2, pady=6)
        self._buttons.append(btn_clear)

        hint_text = (
            "Сверка input cpp и output cpp"
            if self._ui_lang == "ru"
            else "Compare input cpp and output cpp"
        )
        self.hint_lbl = tk.Label(
            self.toolbar,
            text=hint_text,
            font=ui_font,
        )
        self.hint_lbl.pack(side="left", padx=10)

        self.top_sep = tk.Frame(self, height=1)
        self.top_sep.pack(side="top", fill="x")

        self.console = tk.Frame(self, height=180)
        self.console.pack(side="bottom", fill="x")
        self.console.pack_propagate(False)

        console_top = tk.Frame(self.console, height=28)
        console_top.pack(side="top", fill="x")
        self.console_top = console_top

        self.copy_btn = MinimalButton(console_top, "Copy", self._copy_log, font=("Segoe UI", 8))
        self.copy_btn.pack(side="right", padx=10, pady=2)

        self.log_text = tk.Text(
            self.console,
            font=mono_font,
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=18,
            pady=4,
            wrap="word",
            state="disabled",
        )
        self.log_text.pack(side="top", fill="both", expand=True)

        self.panes = tk.Frame(self)
        self.panes.pack(side="top", fill="both", expand=True)
        self.panes.columnconfigure(0, weight=1, uniform="cpp_col")
        self.panes.columnconfigure(1, weight=1, uniform="cpp_col")
        self.panes.rowconfigure(0, weight=1)

        self.left_panel = tk.Frame(self.panes)
        self.left_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 1))
        self.left_head = tk.Frame(self.left_panel, height=32)
        self.left_head.pack(side="top", fill="x")
        self.left_lbl = tk.Label(self.left_head, text="input cpp", font=ui_font, padx=14)
        self.left_lbl.pack(side="left", pady=5)
        btn_load_in = MinimalButton(
            self.left_head,
            "Load",
            lambda: self._load_file(self.input_editor, self.input_hl, "input cpp"),
            font=ui_font,
        )
        btn_load_in.pack(side="right", padx=8, pady=3)
        self._buttons.append(btn_load_in)

        self.input_editor = CodeEditor(self.left_panel, theme=theme)
        self.input_editor.pack(side="top", fill="both", expand=True)
        self.input_hl = _create_syntax_highlighter(self._gen_module, self.input_editor.text, theme=theme)
        self.input_hl.set_mode("cpp")
        self.input_editor.set_listener(self.input_hl.schedule)

        self.right_panel = tk.Frame(self.panes)
        self.right_panel.grid(row=0, column=1, sticky="nsew")
        self.right_head = tk.Frame(self.right_panel, height=32)
        self.right_head.pack(side="top", fill="x")
        self.right_lbl = tk.Label(self.right_head, text="output cpp", font=ui_font, padx=14)
        self.right_lbl.pack(side="left", pady=5)
        btn_load_out = MinimalButton(
            self.right_head,
            "Load",
            lambda: self._load_file(self.output_editor, self.output_hl, "output cpp"),
            font=ui_font,
        )
        btn_load_out.pack(side="right", padx=8, pady=3)
        self._buttons.append(btn_load_out)

        self.output_editor = CodeEditor(self.right_panel, theme=theme)
        self.output_editor.pack(side="top", fill="both", expand=True)
        self.output_hl = _create_syntax_highlighter(self._gen_module, self.output_editor.text, theme=theme)
        self.output_hl.set_mode("cpp")
        self.output_editor.set_listener(self.output_hl.schedule)

        self.apply_theme(theme)
        self.after(20, lambda: _apply_windows_titlebar(self, self._theme))
        init_msg = (
            "Загрузите или вставьте код в оба поля и нажмите Run"
            if self._ui_lang == "ru"
            else "Load or paste code into both panes and click Run"
        )
        self._write_log(init_msg, kind="info")

    def set_context(self, gen_module: str, ui_lang: str) -> None:
        self._ui_lang = ui_lang
        self.hint_lbl.configure(
            text=(
                "Сверка input cpp и output cpp"
                if self._ui_lang == "ru"
                else "Compare input cpp and output cpp"
            )
        )
        if self._gen_module != gen_module:
            self._gen_module = gen_module
            self.input_hl = _create_syntax_highlighter(gen_module, self.input_editor.text, theme=self._theme)
            self.input_hl.set_mode("cpp")
            self.input_editor.set_listener(self.input_hl.schedule)
            self.input_hl.refresh()

            self.output_hl = _create_syntax_highlighter(gen_module, self.output_editor.text, theme=self._theme)
            self.output_hl.set_mode("cpp")
            self.output_editor.set_listener(self.output_hl.schedule)
            self.output_hl.refresh()

    def apply_theme(self, theme: str) -> None:
        self._theme = theme
        t = APP_THEMES[theme]
        self.configure(bg=t["surface_bg"])
        self.toolbar.configure(bg=t["toolbar_bg"])
        self.hint_lbl.configure(bg=t["toolbar_bg"], fg=t["text_muted"])
        self.top_sep.configure(bg=t["border"])
        self.panes.configure(bg=t["border"])
        for panel, head, lbl in (
            (self.left_panel, self.left_head, self.left_lbl),
            (self.right_panel, self.right_head, self.right_lbl),
        ):
            panel.configure(bg=t["surface_bg"])
            head.configure(bg=t["sidebar_bg"])
            lbl.configure(bg=t["sidebar_bg"], fg=t["text_muted"])

        self.console.configure(bg=t["console_bg"])
        self.console_top.configure(bg=t["console_bg"])
        self.log_text.configure(bg=t["console_bg"], fg=t["console_fg"])
        self.log_text.tag_configure("prompt_err", foreground=t["prompt_err"])
        self.log_text.tag_configure("prompt_ok", foreground=t["prompt_ok"])
        self.log_text.tag_configure("prompt_info", foreground=t["prompt_info"])

        for btn in self._buttons:
            btn.apply_colors(t["toolbar_bg"], t["text_muted"], t["text_primary"], t["btn_hover"], t["btn_active"])
        self.copy_btn.apply_colors(t["console_bg"], t["text_muted"], t["text_primary"], t["btn_hover"], t["btn_active"])

        self.input_editor.apply_theme(theme)
        self.input_hl.apply_theme(theme)
        self.output_editor.apply_theme(theme)
        self.output_hl.apply_theme(theme)
        _apply_windows_titlebar(self, theme)

    def _copy_log(self) -> None:
        txt = self.log_text.get("1.0", "end-1c").strip()
        if txt:
            self.clipboard_clear()
            self.clipboard_append(txt)

    def _clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _write_log(self, text: str, kind: str = "info") -> None:
        prefix, tag = {
            "err": ("> error: ", "prompt_err"),
            "ok": ("> ok: ", "prompt_ok"),
        }.get(kind, ("> ", "prompt_info"))
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.insert("end", prefix, tag)
        self.log_text.insert("end", text)
        self.log_text.configure(state="disabled")

    def _load_file(self, editor: CodeEditor, hl, label: str) -> None:
        initial_dir = core.ensure_total()
        title = f"Загрузить файл для {label}" if self._ui_lang == "ru" else f"Load file for {label}"
        file_path = filedialog.askopenfilename(
            parent=self,
            title=title,
            initialdir=str(initial_dir),
            filetypes=[("C++ files", "*.cpp *.hpp *.h *.cc *.cxx"), ("All files", "*.*")],
        )
        if not file_path:
            return
        try:
            content = Path(file_path).read_text(encoding="utf-8")
        except OSError as exc:
            err_lbl = "Ошибка чтения файла" if self._ui_lang == "ru" else "File read error"
            self._write_log(f"{err_lbl}: {exc}", kind="err")
            return
        editor.set_text(content)
        hl.refresh()
        ok_msg = (
            f"Загружен {Path(file_path).name} в {label}"
            if self._ui_lang == "ru"
            else f"Loaded {Path(file_path).name} into {label}"
        )
        self._write_log(ok_msg, kind="ok")

    def _run_inspector(self) -> None:
        input_code = self.input_editor.get_text()
        output_code = self.output_editor.get_text()

        try:
            sclti = _load_lang_subpackage(self._gen_module, "inspector")
            inspector_cls = getattr(sclti, "SCLTInspector")
            try:
                inspector = inspector_cls(input_code, output_code, lang=self._ui_lang)
            except TypeError:
                inspector = inspector_cls(input_code, output_code)
            score, level = inspector.run_all_checks()

            in_funcs, _ = sclti.parse_declarations(sclti.tokenize_cpp(input_code))
            out_funcs, _ = sclti.parse_declarations(sclti.tokenize_cpp(output_code))
            new_funcs = [fn for fn in out_funcs if fn not in in_funcs]

            try:
                report = sclti.format_report(inspector, score, level, new_funcs, lang=self._ui_lang)
            except TypeError:
                report = sclti.format_report(inspector, score, level, new_funcs)
        except Exception as exc:
            prefix = "Ошибка анализа" if self._ui_lang == "ru" else "Analysis error"
            self._write_log(f"{prefix}: {exc}", kind="err")
            return

        kind = "ok" if level in ("ВЫСОКИЙ", "СРЕДНИЙ", "HIGH", "MEDIUM") else "err"
        self._write_log(report, kind=kind)


class SCLTApp:
    def __init__(self) -> None:
        _dpi_awareness()
        self.root = tk.Tk()
        if sys.platform == "win32":
            try:
                dpi = self.root.winfo_fpixels("1i")
                if dpi > 0:
                    self.root.tk.call("tk", "scaling", dpi / 72.0)
            except tk.TclError:
                pass
        self.root.title("SCLT")
        self.root.geometry("960x760")
        self.root.minsize(720, 500)
        _apply_window_icon(self.root)

        self._theme = "light"
        self.current: Path | None = None
        self.entries: list[Path] = []
        self._sidebar_visible = False
        self._analysis_win: AnalysisWindow | None = None
        self._toolbar_buttons: list[MinimalButton] = []
        self._compiling = False

        self.lang_map, self.ui_lang = _load_ide_config()
        self.selected_lang: str = next(iter(self.lang_map.keys()), "cpp")

        self.total_dir = Path(core.ensure_total()).resolve()
        self.current_dir = self.total_dir

        self._build_ui()
        self._bind_keys()
        self._apply_theme("light")
        self._refresh_files()
        self._new_file(initial=True)
        self._log("Ready  •  F5 check  •  Comp transpile  •  Decomp restore DSL  •  Ctrl+S save", kind="info")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(20, lambda: _apply_windows_titlebar(self.root, self._theme))

    def run(self) -> None:
        self.root.mainloop()

    def _build_ui(self) -> None:
        ui_font = ("Segoe UI", 9)
        mono_font = pick_mono_font(10)

        self.toolbar = tk.Frame(self.root, height=40)
        self.toolbar.pack(side="top", fill="x")

        btn_files = MinimalButton(self.toolbar, "files", self.toggle_sidebar, font=ui_font)
        btn_files.pack(side="left", padx=(14, 2), pady=6)
        self._toolbar_buttons.append(btn_files)

        btn_new = MinimalButton(self.toolbar, "New", self.action_new, font=ui_font)
        btn_new.pack(side="left", padx=2, pady=6)
        self._toolbar_buttons.append(btn_new)

        btn_save = MinimalButton(self.toolbar, "Save", self.action_save, font=ui_font)
        btn_save.pack(side="left", padx=2, pady=6)
        self._toolbar_buttons.append(btn_save)

        btn_comp = MinimalButton(self.toolbar, "Comp", self.action_comp, font=ui_font)
        btn_comp.pack(side="left", padx=(24, 2), pady=6)
        self._toolbar_buttons.append(btn_comp)

        btn_decomp = MinimalButton(self.toolbar, "Decomp", self.action_decomp, font=ui_font)
        btn_decomp.pack(side="left", padx=2, pady=6)
        self._toolbar_buttons.append(btn_decomp)

        btn_analysis = MinimalButton(self.toolbar, "Analysis", self.action_Analysis, font=ui_font)
        btn_analysis.pack(side="left", padx=2, pady=6)
        self._toolbar_buttons.append(btn_analysis)

        self.prompt_btn = MinimalButton(self.toolbar, "Prompt", self._show_prompt_menu, font=ui_font)
        self.prompt_btn.pack(side="left", padx=2, pady=6)
        self._toolbar_buttons.append(self.prompt_btn)

        self.prompt_menu = tk.Menu(self.root, tearoff=0, font=ui_font, bd=0, relief="flat")
        self.prompt_menu.add_command(label="copy comp", command=lambda: self._copy_prompt("comp"))
        self.prompt_menu.add_command(label="copy decomp", command=lambda: self._copy_prompt("decomp"))

        self.theme_btn = MinimalButton(self.toolbar, "Light", self.toggle_theme, font=ui_font)
        self.theme_btn.pack(side="right", padx=(2, 16), pady=6)
        self._toolbar_buttons.append(self.theme_btn)

        self.lang_btn = MinimalButton(self.toolbar, self.selected_lang, self._show_lang_menu, font=ui_font)
        self.lang_btn.pack(side="right", padx=(2, 2), pady=6)
        self._toolbar_buttons.append(self.lang_btn)

        self.lang_menu = tk.Menu(self.root, tearoff=0, font=ui_font, bd=0, relief="flat")
        self._rebuild_lang_menu()

        self.cursor_lbl = tk.Label(self.toolbar, text="Ln 1, Col 0", font=("Segoe UI", 8))
        self.cursor_lbl.pack(side="right", padx=10)

        self.console = tk.Frame(self.root, height=130)
        self.console.pack(side="bottom", fill="x")
        self.console.pack_propagate(False)

        self.console_top = tk.Frame(self.console, height=28)
        self.console_top.pack(side="top", fill="x")

        self.copy_btn = MinimalButton(self.console_top, "Copy", self._copy_console, font=("Segoe UI", 8))
        self.copy_btn.pack(side="right", padx=14, pady=3)

        self.console_text = tk.Text(
            self.console,
            font=mono_font,
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=22,
            pady=2,
            wrap="word",
            state="disabled",
        )
        self.console_text.pack(side="top", fill="both", expand=True)

        self._body = tk.Frame(self.root)
        self._body.pack(side="top", fill="both", expand=True)

        self._sidebar = tk.Frame(self._body, width=220)
        self._sidebar.pack_propagate(False)

        self.side_top = tk.Frame(self._sidebar)
        self.side_top.pack(side="top", fill="x")

        self.side_header = tk.Label(
            self.side_top,
            text="TOTAL/",
            anchor="w",
            font=("Segoe UI", 8, "bold"),
            padx=12,
            pady=8,
        )
        self.side_header.pack(side="left", fill="x", expand=True)

        self.btn_del = MinimalButton(self.side_top, "Del", self.action_delete_entry, font=("Segoe UI", 8))
        self.btn_del.pack(side="right", padx=(0, 6), pady=4)

        self.btn_ren = MinimalButton(self.side_top, "Ren", self.action_rename_entry, font=("Segoe UI", 8))
        self.btn_ren.pack(side="right", padx=1, pady=4)

        self.btn_mkdir = MinimalButton(self.side_top, "+Dir", self.action_new_folder, font=("Segoe UI", 8))
        self.btn_mkdir.pack(side="right", padx=1, pady=4)

        self.list_frame = tk.Frame(self._sidebar)
        self.list_frame.pack(side="top", fill="both", expand=True, padx=(10, 2), pady=(0, 8))

        self.listbox = tk.Listbox(
            self.list_frame,
            activestyle="none",
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=ui_font,
            exportselection=False,
        )
        self.list_scroll = SlimScrollbar(self.list_frame, orient="vertical", command=self.listbox.yview, thickness=6)
        self.listbox.configure(yscrollcommand=self.list_scroll.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        self.list_scroll.pack(side="right", fill="y")
        self.listbox.bind("<Double-Button-1>", self._on_list_activate)
        self.listbox.bind("<Return>", self._on_list_activate)
        self.listbox.bind("<Button-3>", self._show_context_menu)
        self.listbox.bind("<Delete>", lambda _e: self.action_delete_entry())
        self.listbox.bind("<F2>", lambda _e: self.action_rename_entry())

        self.file_menu = tk.Menu(self.root, tearoff=0, font=ui_font, bd=0, relief="flat")
        self.file_menu.add_command(label="New .cpp File", command=self.action_new)
        self.file_menu.add_command(label="New Folder", command=self.action_new_folder)
        self.file_menu.add_separator()
        self.file_menu.add_command(label="Rename", command=self.action_rename_entry)
        self.file_menu.add_command(label="Delete", command=self.action_delete_entry)

        self._side_sep = tk.Frame(self._body, width=1)

        self.editor = CodeEditor(self._body, theme=self._theme)
        self.editor.pack(side="left", fill="both", expand=True)
        gen_module = self.lang_map.get(self.selected_lang, "genCpp")
        self.highlighter = _create_syntax_highlighter(gen_module, self.editor.text, theme=self._theme)
        self.highlighter.set_mode("sclt")
        self.editor.set_listener(self._on_edit)

    def _reload_config(self) -> None:
        fresh_map, fresh_lang = _load_ide_config()
        if fresh_map:
            self.lang_map = fresh_map
            if self.selected_lang not in self.lang_map:
                self.selected_lang = next(iter(self.lang_map.keys()), "cpp")
                self.lang_btn.configure(text=self.selected_lang)
            self._rebuild_lang_menu()
        self.ui_lang = fresh_lang

    def _show_prompt_menu(self) -> None:
        self._reload_config()
        x = self.prompt_btn.winfo_rootx()
        y = self.prompt_btn.winfo_rooty() + self.prompt_btn.winfo_height()
        try:
            self.prompt_menu.tk_popup(x, y)
        finally:
            self.prompt_menu.grab_release()

    def _copy_prompt(self, kind: str) -> None:
        self._reload_config()
        gen_module = self.lang_map.get(self.selected_lang, "genCpp")
        try:
            prompt_text = _get_prompt_text(gen_module, self.ui_lang, kind)
        except Exception as exc:
            self._log(str(exc), kind="err")
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(prompt_text)
        self.root.update_idletasks()
        label = "compile prompt" if kind == "comp" else "decompile prompt"
        if self.ui_lang == "ru":
            msg = f"Скопирован {'промпт компиляции' if kind == 'comp' else 'промпт декомпиляции'} ({self.selected_lang}, RU)"
        else:
            msg = f"Copied {label} ({self.selected_lang}, EN)"
        self._log(msg, kind="ok")

    def _rebuild_lang_menu(self) -> None:
        self.lang_menu.delete(0, "end")
        for lang_name in self.lang_map:
            self.lang_menu.add_command(
                label=lang_name,
                command=lambda l=lang_name: self._select_lang(l),
            )

    def _show_lang_menu(self) -> None:
        self._reload_config()
        x = self.lang_btn.winfo_rootx()
        y = self.lang_btn.winfo_rooty() + self.lang_btn.winfo_height()
        try:
            self.lang_menu.tk_popup(x, y)
        finally:
            self.lang_menu.grab_release()

    def _select_lang(self, lang_name: str) -> None:
        self._reload_config()
        self.selected_lang = lang_name
        self.lang_btn.configure(text=lang_name)
        gen_name = self.lang_map.get(lang_name, "genCpp")

        cur_mode = self._detect_hl_mode(self.editor.get_text())
        self.highlighter = _create_syntax_highlighter(gen_name, self.editor.text, theme=self._theme)
        self.highlighter.set_mode(cur_mode)
        self.highlighter.refresh()

        if self._analysis_win is not None and self._analysis_win.winfo_exists():
            self._analysis_win.set_context(gen_name, self.ui_lang)
        self._log(f"Target language: {lang_name} ({gen_name}, {self.ui_lang})", kind="info")

    def _apply_theme(self, theme: str) -> None:
        self._theme = theme
        t = APP_THEMES[theme]
        self.theme_btn.configure(text="Light" if theme == "light" else "Dark")

        self.root.configure(bg=t["surface_bg"])
        self.toolbar.configure(bg=t["toolbar_bg"])
        self.cursor_lbl.configure(bg=t["toolbar_bg"], fg=t["text_muted"])

        for btn in self._toolbar_buttons:
            btn.apply_colors(t["toolbar_bg"], t["text_muted"], t["text_primary"], t["btn_hover"], t["btn_active"])

        self._body.configure(bg=t["surface_bg"])
        self._sidebar.configure(bg=t["sidebar_bg"])
        self.side_top.configure(bg=t["sidebar_bg"])
        self.side_header.configure(bg=t["sidebar_bg"], fg=t["text_muted"])
        for sb_btn in (self.btn_mkdir, self.btn_ren, self.btn_del):
            sb_btn.apply_colors(t["sidebar_bg"], t["text_muted"], t["text_primary"], t["btn_hover"], t["btn_active"])

        self.list_frame.configure(bg=t["sidebar_bg"])
        self.listbox.configure(
            bg=t["sidebar_bg"],
            fg=t["text_primary"],
            selectbackground=t["list_select_bg"],
            selectforeground=t["list_select_fg"],
        )
        self.list_scroll.apply_colors(t["sidebar_bg"], t["scroll_thumb"], t["scroll_hover"])
        for menu in (self.file_menu, self.lang_menu, self.prompt_menu):
            menu.configure(
                bg=t["sidebar_bg"],
                fg=t["text_primary"],
                activebackground=t["list_select_bg"],
                activeforeground=t["list_select_fg"],
                relief="flat",
                borderwidth=0,
                activeborderwidth=0,
            )
            try:
                menu.configure(bordercolor=t["sidebar_bg"])
            except tk.TclError:
                pass
        self._side_sep.configure(bg=t["border"])

        self.console.configure(bg=t["console_bg"])
        self.console_top.configure(bg=t["console_bg"])
        self.copy_btn.apply_colors(t["console_bg"], t["text_muted"], t["text_primary"], t["btn_hover"], t["btn_active"])
        self.console_text.configure(bg=t["console_bg"], fg=t["console_fg"])
        self.console_text.tag_configure("prompt_err", foreground=t["prompt_err"], font=(self.console_text.cget("font"), 10, "bold"))
        self.console_text.tag_configure("prompt_ok", foreground=t["prompt_ok"], font=(self.console_text.cget("font"), 10, "bold"))
        self.console_text.tag_configure("prompt_info", foreground=t["prompt_info"], font=(self.console_text.cget("font"), 10, "bold"))

        self.editor.text.tag_configure("compile_anim", background=t["anim_line_bg"])
        self.editor.apply_theme(theme)
        self.highlighter.apply_theme(theme)
        _apply_windows_titlebar(self.root, theme)

        if self._analysis_win is not None and self._analysis_win.winfo_exists():
            self._analysis_win.apply_theme(theme)

    def toggle_theme(self) -> None:
        self._apply_theme("dark" if self._theme == "light" else "light")

    def toggle_sidebar(self) -> None:
        if self._sidebar_visible:
            self._sidebar.pack_forget()
            self._side_sep.pack_forget()
            self._sidebar_visible = False
        else:
            self.editor.pack_forget()
            self._sidebar.pack(side="left", fill="y")
            self._side_sep.pack(side="left", fill="y")
            self.editor.pack(side="left", fill="both", expand=True)
            self._sidebar_visible = True

    def _bind_keys(self) -> None:
        self.root.bind("<Control-KeyPress>", self._ctrl_key)
        self.root.bind("<F5>", lambda _e: self.action_check())

    def _ctrl_key(self, event):
        key = event.keysym.lower()
        if key in SAVE_KEYS:
            self.action_save()
            return "break"
        if key in NEW_KEYS:
            self.action_new()
            return "break"
        if key in {"b", "и"}:
            self.toggle_sidebar()
            return "break"
        return None

    def _log(self, message: str, kind: str = "info") -> None:
        prefix, tag = {
            "err": ("> error: ", "prompt_err"),
            "ok": ("> ok: ", "prompt_ok"),
        }.get(kind, ("> ", "prompt_info"))
        self.console_text.configure(state="normal")
        self.console_text.delete("1.0", "end")
        self.console_text.insert("end", prefix, tag)
        self.console_text.insert("end", message)
        self.console_text.configure(state="disabled")

    def _copy_console(self) -> None:
        txt = self.console_text.get("1.0", "end-1c").strip()
        if txt:
            self.root.clipboard_clear()
            self.root.clipboard_append(txt)
            self.root.update_idletasks()

    def _update_title(self) -> None:
        if self.current:
            try:
                rel = self.current.relative_to(self.total_dir).as_posix()
            except ValueError:
                rel = self.current.name
        else:
            rel = "untitled.cpp"
        star = " *" if self.editor.is_dirty() else ""
        self.root.title(f"SCLT — {rel}{star}")

    def _detect_hl_mode(self, content: str) -> str:
        if re.search(r"(^\s*#include\b|\bint\s+main\s*\(|\bstd::)", content, re.M):
            return "cpp"
        return "sclt"

    def _on_edit(self) -> None:
        if self._compiling:
            return
        self.highlighter.schedule()
        self._update_title()
        line, col = self.editor.get_cursor_pos()
        self.cursor_lbl.configure(text=f"Ln {line}, Col {col}")

    def _rel_path(self, path: Path) -> str:
        try:
            rel = path.relative_to(self.total_dir).as_posix()
            return "TOTAL/" if rel == "." else f"TOTAL/{rel}"
        except ValueError:
            return path.name

    def _refresh_files(self) -> None:
        self.current_dir.mkdir(parents=True, exist_ok=True)
        self.side_header.configure(text=self._rel_path(self.current_dir))
        self.entries = []
        self.listbox.delete(0, "end")

        if self.current_dir != self.total_dir:
            self.entries.append(self.current_dir.parent)
            self.listbox.insert("end", "  ..")

        items = sorted(
            self.current_dir.iterdir(),
            key=lambda p: (not p.is_dir(), p.name.lower()),
        )
        for p in items:
            if p.name.startswith("_analysis_"):
                continue
            self.entries.append(p)
            prefix = "  / " if p.is_dir() else "  "
            self.listbox.insert("end", f"{prefix}{p.name}")

        if self.current is not None:
            for i, path in enumerate(self.entries):
                if path == self.current:
                    self.listbox.selection_set(i)
                    self.listbox.see(i)
                    break

    def _selected_entry(self) -> Path | None:
        sel = self.listbox.curselection()
        if not sel:
            return None
        idx = sel[0]
        if 0 <= idx < len(self.entries):
            entry = self.entries[idx]
            if self.current_dir != self.total_dir and idx == 0:
                return None
            return entry
        return None

    def _show_context_menu(self, event) -> None:
        idx = self.listbox.nearest(event.y)
        if 0 <= idx < self.listbox.size():
            bbox = self.listbox.bbox(idx)
            if bbox and bbox[1] <= event.y <= bbox[1] + bbox[3]:
                self.listbox.selection_clear(0, "end")
                self.listbox.selection_set(idx)
                self.listbox.activate(idx)
            else:
                self.listbox.selection_clear(0, "end")
        else:
            self.listbox.selection_clear(0, "end")

        has_target = self._selected_entry() is not None
        state = "normal" if has_target else "disabled"
        self.file_menu.entryconfigure("Rename", state=state)
        self.file_menu.entryconfigure("Delete", state=state)
        try:
            self.file_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.file_menu.grab_release()

    def _confirm_discard(self) -> bool:
        if not self.editor.is_dirty():
            return True
        msg = (
            "Сохранить изменения перед продолжением?"
            if self.ui_lang == "ru"
            else "Save changes before continuing?"
        )
        answer = messagebox.askyesnocancel("SCLT", msg)
        if answer is None:
            return False
        if answer:
            return self.action_save()
        return True

    def _on_list_activate(self, _event=None) -> None:
        sel = self.listbox.curselection()
        if not sel:
            return
        path = self.entries[sel[0]]
        if path.is_dir():
            self.current_dir = path
            self._refresh_files()
            return
        if path == self.current:
            return
        if not self._confirm_discard():
            return
        try:
            content = path.read_text(encoding="utf-8")
        except OSError as exc:
            self._log(f"Failed to open {path.name}: {exc}", kind="err")
            return
        self.current = path
        self.editor.set_text(content)
        self.highlighter.set_mode(self._detect_hl_mode(content))
        self._update_title()
        self._log(f"Opened {self._rel_path(path)}", kind="info")
        self.editor.focus_text()

    def action_new_folder(self) -> None:
        folder_name = simpledialog.askstring(
            "New Folder",
            "Folder name:",
            parent=self.root,
        )
        if not folder_name:
            return
        clean_name = Path(folder_name).name
        if not clean_name:
            return
        target = self.current_dir / clean_name
        if target.exists():
            self._log(f"Already exists: {clean_name}", kind="err")
            return
        try:
            target.mkdir(parents=True, exist_ok=False)
        except OSError as exc:
            self._log(f"Folder error: {exc}", kind="err")
            return
        self._refresh_files()
        self._log(f"Created folder: {self._rel_path(target)}", kind="ok")

    def action_rename_entry(self) -> None:
        target = self._selected_entry()
        if target is None:
            self._log("Select a file or folder to rename", kind="info")
            return
        new_name = simpledialog.askstring(
            "Rename",
            "New name:",
            initialvalue=target.name,
            parent=self.root,
        )
        if not new_name or new_name == target.name:
            return
        clean_name = Path(new_name).name
        if not clean_name:
            return
        dest = target.parent / clean_name
        if dest.exists():
            self._log(f"Target already exists: {clean_name}", kind="err")
            return
        was_current = self.current == target
        was_inside = False
        if self.current is not None and target.is_dir():
            try:
                rel_sub = self.current.relative_to(target)
                was_inside = True
            except ValueError:
                rel_sub = None
        else:
            rel_sub = None

        try:
            target.rename(dest)
        except OSError as exc:
            self._log(f"Rename error: {exc}", kind="err")
            return

        if was_current:
            self.current = dest
            self._update_title()
        elif was_inside and rel_sub is not None:
            self.current = dest / rel_sub
            self._update_title()

        self._refresh_files()
        self._log(f"Renamed to {dest.name}", kind="ok")

    def action_delete_entry(self) -> None:
        target = self._selected_entry()
        if target is None:
            self._log("Select a file or folder to delete", kind="info")
            return
        kind_label = "folder" if target.is_dir() else "file"
        if not messagebox.askyesno("Delete", f"Delete {kind_label} '{target.name}'?", parent=self.root):
            return

        reset_editor = False
        if self.current is not None:
            if self.current == target:
                reset_editor = True
            elif target.is_dir():
                try:
                    self.current.relative_to(target)
                    reset_editor = True
                except ValueError:
                    pass

        try:
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
        except OSError as exc:
            self._log(f"Delete error: {exc}", kind="err")
            return

        if reset_editor:
            self.current = None
            starter = getattr(core, "STARTER", "")
            self.editor.set_text(starter)
            self.highlighter.set_mode(self._detect_hl_mode(starter))
            self._update_title()

        self._refresh_files()
        self._log(f"Deleted: {target.name}", kind="ok")

    def _new_file(self, initial: bool = False) -> None:
        if not initial and not self._confirm_discard():
            return
        self.current = None
        starter = getattr(core, "STARTER", "")
        self.editor.set_text(starter)
        self.highlighter.set_mode(self._detect_hl_mode(starter))
        self._refresh_files()
        self._update_title()
        if not initial:
            self._log("New .cpp file (unsaved)", kind="info")
        self.editor.focus_text()

    def action_new(self) -> None:
        self._new_file()

    def action_save(self) -> bool:
        if self.current is None:
            name = simpledialog.askstring(
                "Save",
                "File name (.cpp):",
                initialvalue="program.cpp",
                parent=self.root,
            )
            if not name:
                return False
            p = Path(name)
            if not p.suffix:
                p = p.with_suffix(".cpp")
            target = self.current_dir / p.name
        else:
            target = self.current

        content = self.editor.get_text()
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        except OSError as exc:
            self._log(f"Save error: {exc}", kind="err")
            return False

        self.current = target
        self.editor.mark_clean()
        self.highlighter.set_mode(self._detect_hl_mode(content))
        self._refresh_files()
        self._update_title()
        self._log(f"Saved: {self._rel_path(target)}", kind="ok")
        return True

    def _create_transpiler(self):
        gen_module = self.lang_map.get(self.selected_lang, "genCpp")
        sclt = _load_lang_subpackage(gen_module, "parser")
        transpiler_cls = getattr(sclt, "SCLTTranspiler")
        try:
            return transpiler_cls(gen_module=gen_module, lang=self.ui_lang)
        except TypeError:
            try:
                return transpiler_cls(gen_module=gen_module)
            except TypeError:
                return transpiler_cls()

    def action_check(self) -> None:
        if self._compiling:
            return
        self._reload_config()
        try:
            transpiler = self._create_transpiler()
            transpiler.transpile(self.editor.get_text())
        except Exception as exc:
            err_msg = str(exc)
            err_line = _extract_error_line(err_msg)
            if err_line is not None:
                self.editor.show_error(err_line)
            self._log(err_msg, kind="err")
            return
        self.editor.clear_error()
        self._log(f"Syntax & memory OK • AI tasks: {transpiler.ai_tasks_count}", kind="ok")

    def _animate_in_place(
        self,
        source_code: str,
        target_code: str,
        finish_msg: str,
        hl_mode: str = "cpp",
        write_to_disk: bool = False,
    ) -> None:
        src_lines = source_code.splitlines()
        dst_lines = target_code.splitlines()
        total_steps = max(len(src_lines), len(dst_lines), 1)
        delay = max(12, min(45, 700 // total_steps))

        def step(idx: int) -> None:
            if not self._compiling:
                return
            if idx < total_steps:
                head = dst_lines[: idx + 1]
                tail = src_lines[idx + 1 :]
                merged = "\n".join(head + tail)

                self.editor.text.configure(state="normal")
                self.editor.text.delete("1.0", "end")
                self.editor.text.insert("1.0", merged)
                self.editor.text.tag_remove("compile_anim", "1.0", "end")
                line_no = idx + 1
                self.editor.text.tag_add("compile_anim", f"{line_no}.0", f"{line_no}.end+1c")
                self.editor.text.see(f"{line_no}.0")
                self.editor.text.configure(state="disabled")

                self.root.after(delay, lambda: step(idx + 1))
            else:
                self.editor.text.configure(state="normal")
                self.editor.text.tag_remove("compile_anim", "1.0", "end")
                self.editor.text.delete("1.0", "end")
                self.editor.text.insert("1.0", target_code)
                self.highlighter.set_mode(hl_mode)
                self.highlighter.refresh()
                self._compiling = False

                if self.current is not None:
                    if write_to_disk:
                        try:
                            self.current.write_text(target_code, encoding="utf-8")
                            self.editor.mark_clean()
                        except OSError as exc:
                            self._log(f"Write error: {exc}", kind="err")
                            return
                    else:
                        self.editor.mark_clean()

                self._refresh_files()
                self._update_title()
                self._log(finish_msg, kind="ok")

        step(0)

    def action_comp(self) -> None:
        if self._compiling:
            return

        self._reload_config()
        source_code = self.editor.get_text()
        self.editor.clear_error()
        self._compiling = True
        self.editor.text.configure(state="disabled")
        self._log(f"Compiling ({self.selected_lang}) line by line...", kind="info")

        name = self.current.stem if self.current else "program"
        gen_module = self.lang_map.get(self.selected_lang, "genCpp")
        try:
            result = core.compile_sclt(
                source_code,
                name=name,
                root=self.root,
                target_path=self.current,
                gen_module=gen_module,
                lang=self.ui_lang,
            )
        except TypeError:
            result = core.compile_sclt(
                source_code,
                name=name,
                root=self.root,
                target_path=self.current,
                gen_module=gen_module,
            )

        if not result.ok:
            self._animate_error_and_rollback(source_code, result.error or "Transpilation error", result.error_line)
            return

        cpp_code = result.cpp
        tasks_count = result.tasks
        if result.copied:
            clip = "copied to clipboard"
        elif result.prompt_path is not None:
            clip = f"saved: {self._rel_path(result.prompt_path)}"
        else:
            clip = "clipboard unavailable"

        target_info = self._rel_path(self.current) if self.current is not None else "buffer updated (unsaved)"
        msg = f"Compiled [{self.selected_lang}] in-place: {target_info} • AI tasks: {tasks_count} • {clip}"
        self._animate_in_place(source_code, cpp_code, msg, hl_mode="cpp", write_to_disk=False)

    def action_decomp(self) -> None:
        if self._compiling:
            return

        self._reload_config()
        source_code = self.editor.get_text()
        self.editor.clear_error()
        self._compiling = True
        self.editor.text.configure(state="disabled")
        self._log("Decompiling line by line...", kind="info")

        try:
            gen_module = self.lang_map.get(self.selected_lang, "genCpp")
            scltd = _load_lang_subpackage(gen_module, "decompiler")
            decomp_cls = getattr(scltd, "SCLTDecompiler")
            try:
                decomp = decomp_cls(lang=self.ui_lang)
            except TypeError:
                decomp = decomp_cls()
            dsl_code = decomp.decompile(source_code)
            if not dsl_code.strip():
                err_txt = (
                    "Не удалось восстановить DSL из текущего кода"
                    if self.ui_lang == "ru"
                    else "Failed to restore DSL from current code"
                )
                raise SyntaxError(err_txt)
        except Exception as exc:
            err_msg = str(exc)
            self._animate_error_and_rollback(source_code, err_msg, _extract_error_line(err_msg))
            return

        target_info = self._rel_path(self.current) if self.current is not None else "buffer updated (unsaved)"
        msg = f"Decompiled in-place: {target_info}"
        self._animate_in_place(source_code, dsl_code, msg, hl_mode="sclt", write_to_disk=True)

    def _animate_error_and_rollback(self, backup_code: str, err_msg: str, err_line: int | None) -> None:
        src_lines = backup_code.splitlines()
        stop_line = min(err_line, len(src_lines)) if err_line and err_line > 0 else len(src_lines)
        stop_line = max(stop_line, 1)
        delay = max(12, min(40, 450 // stop_line))

        def scan(idx: int) -> None:
            if idx < stop_line:
                self.editor.text.configure(state="normal")
                self.editor.text.tag_remove("compile_anim", "1.0", "end")
                line_no = idx + 1
                self.editor.text.tag_add("compile_anim", f"{line_no}.0", f"{line_no}.end+1c")
                self.editor.text.see(f"{line_no}.0")
                self.editor.text.configure(state="disabled")
                self.root.after(delay, lambda: scan(idx + 1))
            else:
                self.editor.text.configure(state="normal")
                self.editor.text.tag_remove("compile_anim", "1.0", "end")
                if err_line is not None:
                    self.editor.show_error(err_line)
                self._log(f"{err_msg} — rolling back...", kind="err")
                self.editor.text.configure(state="disabled")
                self.root.after(850, finish_rollback)

        def finish_rollback() -> None:
            self.editor.text.configure(state="normal")
            self.editor.text.delete("1.0", "end")
            self.editor.text.insert("1.0", backup_code)
            self.highlighter.refresh()
            self._compiling = False
            self._update_title()
            self._log(f"{err_msg} (changes rolled back)", kind="err")

        scan(0)

    def action_Analysis(self) -> None:
        self._reload_config()
        gen_module = self.lang_map.get(self.selected_lang, "genCpp")
        if self._analysis_win is not None and self._analysis_win.winfo_exists():
            self._analysis_win.set_context(gen_module, self.ui_lang)
            self._analysis_win.lift()
            self._analysis_win.focus_force()
            return
        self._analysis_win = AnalysisWindow(
            self.root,
            theme=self._theme,
            gen_module=gen_module,
            ui_lang=self.ui_lang,
        )

    def _on_close(self) -> None:
        if self._confirm_discard():
            self.root.destroy()