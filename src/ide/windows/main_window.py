from __future__ import annotations

from pathlib import Path
import re
import shutil
import sys
import tkinter as tk
from tkinter import messagebox, simpledialog

import core
from .analysis import AnalysisWindow
from .dcl import DCLWindow
from .editor import CodeEditor, SlimScrollbar
from .settings import SettingsWindow
from ..mine_ide import (
    APP_THEMES,
    BorderlessPopup,
    FONTS,
    MinimalButton,
    NEW_KEYS,
    RUN_KEYS,
    SAVE_KEYS,
    SIDEBAR_KEYS,
    apply_window_icon,
    apply_windows_titlebar,
    center_over_parent,
    clean_pkg_name,
    create_syntax_highlighter,
    ensure_runtime_sys_path,
    extract_error_line,
    get_pkg_file_ext,
    get_prompt_text,
    load_compilers_config,
    load_lang_subpackage,
    run_external_compiler,
    setup_dpi_awareness,
)

ensure_runtime_sys_path()


class SCLTApp:
    def __init__(self) -> None:
        setup_dpi_awareness()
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
        apply_window_icon(self.root)

        core.reload_app_config()
        self.lang_map = dict(core.LANG_PACKAGES)
        self.ui_lang = core.APP_CONFIG["LANG"]
        self._theme = core.APP_CONFIG["THEME"]
        self.selected_lang: str = next(iter(self.lang_map.keys()), "cpp")

        self.current: Path | None = None
        self.entries: list[Path] = []
        self._sidebar_visible = False
        self._analysis_win: AnalysisWindow | None = None
        self._settings_win: SettingsWindow | None = None
        self._dcl_win: DCLWindow | None = None
        self._active_popup: BorderlessPopup | None = None
        self._toolbar_buttons: list[MinimalButton] = []
        self._compiling = False
        self._running_external = False

        self.total_dir = Path(core.ensure_total()).resolve()
        self.current_dir = self.total_dir

        self._build_ui()
        self._bind_keys()
        self._apply_theme(self._theme)
        self._refresh_files()
        self._new_file(initial=True)
        self._log("Ready  •  F5 check  •  Ctrl+R run DSL / compiler  •  Ctrl+S save", kind="info")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(20, lambda: apply_windows_titlebar(self.root, self._theme))

    def run(self) -> None:
        self.root.mainloop()

    def _build_ui(self) -> None:
        ui_font = FONTS["ui"]
        mono_font = FONTS["mono"]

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

        self.theme_btn = MinimalButton(self.toolbar, "Light", self.toggle_theme, font=ui_font)
        self.theme_btn.pack(side="right", padx=(2, 16), pady=6)
        self._toolbar_buttons.append(self.theme_btn)

        self.lang_btn = MinimalButton(self.toolbar, self.selected_lang, self._show_lang_menu, font=ui_font)
        self.lang_btn.pack(side="right", padx=2, pady=6)
        self._toolbar_buttons.append(self.lang_btn)

        self.settings_btn = MinimalButton(self.toolbar, "Settings", self.action_settings, font=ui_font)
        self.settings_btn.pack(side="right", padx=2, pady=6)
        self._toolbar_buttons.append(self.settings_btn)

        self.run_btn = MinimalButton(self.toolbar, "Run", self.action_run_compiler, font=FONTS["ui_bold"])
        self.run_btn.pack(side="right", padx=2, pady=6)
        self._toolbar_buttons.append(self.run_btn)

        self.cursor_lbl = tk.Label(self.toolbar, text="Ln 1, Col 0", font=FONTS["ui_small"])
        self.cursor_lbl.pack(side="right", padx=10)

        self.console = tk.Frame(self.root, height=130)
        self.console.pack(side="bottom", fill="x")
        self.console.pack_propagate(False)

        self.console_top = tk.Frame(self.console, height=28)
        self.console_top.pack(side="top", fill="x")

        self.copy_btn = MinimalButton(self.console_top, "Copy", self._copy_console, font=FONTS["ui_small"])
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
            font=FONTS["ui_small_bold"],
            padx=12,
            pady=8,
        )
        self.side_header.pack(side="left", fill="x", expand=True)

        self.btn_del = MinimalButton(self.side_top, "Del", self.action_delete_entry, font=FONTS["ui_small"])
        self.btn_del.pack(side="right", padx=(0, 6), pady=4)

        self.btn_ren = MinimalButton(self.side_top, "Ren", self.action_rename_entry, font=FONTS["ui_small"])
        self.btn_ren.pack(side="right", padx=1, pady=4)

        self.btn_mkdir = MinimalButton(self.side_top, "+Dir", self.action_new_folder, font=FONTS["ui_small"])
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

        self._side_sep = tk.Frame(self._body, width=1)

        self.editor = CodeEditor(self._body, theme=self._theme)
        self.editor.pack(side="left", fill="both", expand=True)
        gen_module = self.lang_map.get(self.selected_lang, core.DEFAULT_GEN_MODULE)
        self.highlighter = create_syntax_highlighter(gen_module, self.editor.text, theme=self._theme)
        self.highlighter.set_mode("sclt")
        self.editor.set_listener(self._on_edit)
        self.editor.set_font_listener(self._apply_font_size_global)

    def _apply_font_size_global(self, size: int) -> None:
        try:
            self.editor.apply_font_size(size)
        except Exception:
            pass
        try:
            from .. import mine_ide
            mine_ide.invalidate_mono_font()
        except Exception:
            pass

    def _dsl_validator(self):
        """Возвращает (is_valid_dsl_code, validate_dsl_before_sim) для активного пакета языка."""
        gen_module = self.lang_map.get(self.selected_lang, core.DEFAULT_GEN_MODULE)

        try:
            mod = load_lang_subpackage(gen_module, "dsl_test")
            return getattr(mod, "is_valid_dsl_code"), getattr(mod, "validate_dsl_before_sim")
        except ImportError:
            pass

        try:
            from .dsl_test import is_valid_dsl_code, validate_dsl_before_sim
            return is_valid_dsl_code, validate_dsl_before_sim
        except ImportError:
            pass

        def _stub_is_valid(_code: str) -> bool:
            return True

        def _stub_validate(_code: str, ui_lang: str = "eng"):
            return True, "", None

        return _stub_is_valid, _stub_validate

    def _apply_hl_for_editor(self, source_code: str | None = None) -> None:
        """Переключает подсветку по содержимому: DSL → sclt, C++ → cpp.

        Вызывается перед Comp/Decomp/F5/Run и при загрузке/создании файла,
        чтобы пользователь визуально видел, как распознан текущий код.
        """
        if source_code is None:
            source_code = self.editor.get_text()
        if not source_code.strip():
            return
        is_valid_dsl_code, _ = self._dsl_validator()
        mode = "sclt" if is_valid_dsl_code(source_code) else "cpp"
        try:
            self.highlighter.set_mode(mode)
            self.highlighter.refresh()
        except Exception:
            pass

    def _close_popup(self) -> None:
        if self._active_popup is not None:
            self._active_popup.close()
            self._active_popup = None

    def _reload_config(self) -> None:
        core.reload_app_config()
        if core.LANG_PACKAGES:
            self.lang_map = dict(core.LANG_PACKAGES)
            if self.selected_lang not in self.lang_map:
                self.selected_lang = next(iter(self.lang_map.keys()), "cpp")
            self.lang_btn.configure(text=self.selected_lang)
        self.ui_lang = core.APP_CONFIG["LANG"]

    def on_settings_updated(self, switch_to_alias: str | None = None) -> None:
        self._reload_config()
        if switch_to_alias and switch_to_alias in self.lang_map:
            self._select_lang(switch_to_alias)
        else:
            gen_name = self.lang_map.get(self.selected_lang, core.DEFAULT_GEN_MODULE)
            if self._analysis_win is not None and self._analysis_win.winfo_exists():
                self._analysis_win.set_context(gen_name, self.ui_lang, lang_alias=self.selected_lang)

    def action_settings(self) -> None:
        self._close_popup()
        self._reload_config()
        if self._settings_win is not None and self._settings_win.winfo_exists():
            center_over_parent(self._settings_win, self.root, 520, 410)
            self._settings_win.lift()
            self._settings_win.focus_force()
            return
        self._settings_win = SettingsWindow(
            self.root,
            app=self,
            theme=self._theme,
            ui_lang=self.ui_lang,
        )

    def _is_dsl_active(self, source_code: str) -> bool:
        hl_mode = getattr(self.highlighter, "mode", None)
        if hl_mode == "sclt":
            return True
        if hl_mode == "cpp":
            return False
        is_valid_dsl_code, _ = self._dsl_validator()
        return is_valid_dsl_code(source_code)

    def _scan_dsl_before_sim(self, source_code: str, on_done) -> None:
        """Построчный 'скан' кода в редакторе перед запуском симуляции DSL."""
        lines = source_code.splitlines()
        total = max(len(lines), 1)
        delay = max(10, min(32, 480 // total))
        is_ru = self.ui_lang == "ru"

        self.editor.clear_error()
        self._compiling = True
        self.editor.text.configure(state="disabled")

        def step(idx: int) -> None:
            if not self._compiling:
                return
            if idx < total:
                line_no = idx + 1
                self.editor.text.configure(state="normal")
                self.editor.text.tag_remove("compile_anim", "1.0", "end")
                self.editor.text.tag_add("compile_anim", f"{line_no}.0", f"{line_no}.end+1c")
                self.editor.text.see(f"{line_no}.0")
                self.editor.text.configure(state="disabled")

                prog_txt = (
                    f"Сканирование DSL ({self.selected_lang}): строка {line_no}/{total}..."
                    if is_ru
                    else f"Scanning DSL ({self.selected_lang}): line {line_no}/{total}..."
                )
                self._log(prog_txt, kind="info")
                self.root.after(delay, lambda: step(idx + 1))
            else:
                self.editor.text.configure(state="normal")
                self.editor.text.tag_remove("compile_anim", "1.0", "end")
                self._compiling = False
                on_done()

        step(0)

    def _open_dsl_simulation(self, source_code: str, gen_module: str) -> None:
        is_ru = self.ui_lang == "ru"
        self.editor.clear_error()

        if self._dcl_win is not None and self._dcl_win.winfo_exists():
            self._dcl_win.apply_theme(self._theme)
            self._dcl_win.set_language(self.ui_lang)
            center_over_parent(self._dcl_win, self.root, 680, 420)
            self._dcl_win.lift()
            self._dcl_win.focus_force()
        else:
            self._dcl_win = DCLWindow(
                self.root,
                theme=self._theme,
                ui_lang=self.ui_lang,
                on_error_line=self._on_dcl_error_line,
            )

        _, validate_dsl_before_sim = self._dsl_validator()
        ok, check_err, err_line = validate_dsl_before_sim(source_code, ui_lang=self.ui_lang)
        if not ok:
            if err_line is not None:
                self.editor.show_error(err_line)
            self._log(check_err, kind="err")
            self._dcl_win.show_validation_error(check_err)
            return

        start_msg = (
            "Запуск симуляции DSL в окне DCL..."
            if is_ru
            else "Running DSL simulation in DCL window..."
        )
        self._log(start_msg, kind="info")
        self._dcl_win.run_simulation(
            source_code=source_code,
            gen_module=gen_module,
            ui_lang=self.ui_lang,
        )

    def _on_dcl_error_line(self, line_no: int | None, err_msg: str) -> None:
        if line_no is not None:
            self.editor.show_error(line_no)
        self._log(err_msg, kind="err")

    def action_run_compiler(self) -> None:
        if self._compiling or self._running_external:
            return
        self._reload_config()

        source_code = self.editor.get_text()
        gen_module = self.lang_map.get(self.selected_lang, core.DEFAULT_GEN_MODULE)
        is_ru = self.ui_lang == "ru"

        # Переключаем подсветку по содержимому — видно, что распознано
        self._apply_hl_for_editor(source_code)

        if self._is_dsl_active(source_code):
            self._scan_dsl_before_sim(
                source_code,
                lambda: self._open_dsl_simulation(source_code, gen_module),
            )
            return

        pkg = clean_pkg_name(gen_module)
        compiler_exe = load_compilers_config().get(pkg, "").strip()

        if not compiler_exe:
            msg = (
                f"Компилятор для '{self.selected_lang}' ({pkg}) не подключён. Укажите его в Settings."
                if is_ru
                else f"Compiler for '{self.selected_lang}' ({pkg}) is not linked. Link it in Settings."
            )
            self._log(msg, kind="err")
            self.action_settings()
            return

        compiler_path = Path(compiler_exe)
        if not compiler_path.is_file():
            msg = (
                f"Файл компилятора не найден: {compiler_exe}"
                if is_ru
                else f"Compiler executable not found: {compiler_exe}"
            )
            self._log(msg, kind="err")
            return

        ext = get_pkg_file_ext(pkg)
        if self.current is None:
            self.total_dir.mkdir(parents=True, exist_ok=True)
            src_path = self.total_dir / f"_run_temp{ext}"
        else:
            src_path = self.current

        try:
            src_path.parent.mkdir(parents=True, exist_ok=True)
            src_path.write_text(source_code, encoding="utf-8")
            if self.current is not None:
                self.editor.mark_clean()
                self._update_title()
        except OSError as exc:
            self._log(f"Write error: {exc}", kind="err")
            return

        self._running_external = True
        start_msg = (
            f"Компиляция ({self.selected_lang}): {compiler_path.name} {src_path.name}..."
            if is_ru
            else f"Compiling ({self.selected_lang}): {compiler_path.name} {src_path.name}..."
        )
        self._log(start_msg, kind="info")
        run_external_compiler(self.root, compiler_path, src_path, self._finish_external_run)

    def _finish_external_run(self, ok: bool, output: str) -> None:
        self._running_external = False
        self._refresh_files()
        self._log(output, kind="ok" if ok else "err")

    def _show_prompt_menu(self) -> None:
        self._close_popup()
        self._reload_config()
        items = [
            ("copy comp", lambda: self._copy_prompt("comp")),
            ("copy decomp", lambda: self._copy_prompt("decomp")),
        ]
        popup = BorderlessPopup(self.root, items, theme=self._theme, min_width=125)
        self._active_popup = popup
        x = self.prompt_btn.winfo_rootx()
        y = self.prompt_btn.winfo_rooty() + self.prompt_btn.winfo_height()
        popup.show_at(x, y)

    def _copy_prompt(self, kind: str) -> None:
        self._reload_config()
        gen_module = self.lang_map.get(self.selected_lang, core.DEFAULT_GEN_MODULE)
        try:
            prompt_text = get_prompt_text(gen_module, self.ui_lang, kind)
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

    def _show_lang_menu(self) -> None:
        self._close_popup()
        self._reload_config()
        items = [
            (lang_name, lambda l=lang_name: self._select_lang(l))
            for lang_name in self.lang_map
        ]
        popup = BorderlessPopup(self.root, items, theme=self._theme, min_width=100)
        self._active_popup = popup
        x = self.lang_btn.winfo_rootx()
        y = self.lang_btn.winfo_rooty() + self.lang_btn.winfo_height()
        popup.show_at(x, y)

    def _select_lang(self, lang_name: str) -> None:
        self._reload_config()
        self.selected_lang = lang_name
        self.lang_btn.configure(text=lang_name)
        gen_name = self.lang_map.get(lang_name, core.DEFAULT_GEN_MODULE)

        cur_mode = self._detect_hl_mode(self.editor.get_text())
        self.highlighter = create_syntax_highlighter(gen_name, self.editor.text, theme=self._theme)
        self.highlighter.set_mode(cur_mode)
        self.highlighter.refresh()

        if self._analysis_win is not None and self._analysis_win.winfo_exists():
            self._analysis_win.set_context(gen_name, self.ui_lang, lang_alias=lang_name)
        self._update_title()
        self._log(f"Target language: {lang_name} ({gen_name}, {self.ui_lang})", kind="info")

    def _apply_theme(self, theme: str) -> None:
        self._close_popup()
        self._theme = "dark" if theme == "dark" else "light"
        t = APP_THEMES[self._theme]
        self.theme_btn.configure(text="Light" if self._theme == "light" else "Dark")

        self.root.configure(bg=str(t["surface_bg"]))
        self.toolbar.configure(bg=str(t["toolbar_bg"]))
        self.cursor_lbl.configure(bg=str(t["toolbar_bg"]), fg=str(t["text_muted"]))

        for btn in self._toolbar_buttons:
            btn.apply_colors(
                str(t["toolbar_bg"]),
                str(t["text_muted"]),
                str(t["text_primary"]),
                str(t["btn_hover"]),
                str(t["btn_active"]),
            )

        self._body.configure(bg=str(t["surface_bg"]))
        self._sidebar.configure(bg=str(t["sidebar_bg"]))
        self.side_top.configure(bg=str(t["sidebar_bg"]))
        self.side_header.configure(bg=str(t["sidebar_bg"]), fg=str(t["text_muted"]))
        for sb_btn in (self.btn_mkdir, self.btn_ren, self.btn_del):
            sb_btn.apply_colors(
                str(t["sidebar_bg"]),
                str(t["text_muted"]),
                str(t["text_primary"]),
                str(t["btn_hover"]),
                str(t["btn_active"]),
            )

        self.list_frame.configure(bg=str(t["sidebar_bg"]))
        self.listbox.configure(
            bg=str(t["sidebar_bg"]),
            fg=str(t["text_primary"]),
            selectbackground=str(t["list_select_bg"]),
            selectforeground=str(t["list_select_fg"]),
        )
        self.list_scroll.apply_colors(str(t["sidebar_bg"]), str(t["scroll_thumb"]), str(t["scroll_hover"]))
        self._side_sep.configure(bg=str(t["border"]))

        self.console.configure(bg=str(t["console_bg"]))
        self.console_top.configure(bg=str(t["console_bg"]))
        self.copy_btn.apply_colors(
            str(t["console_bg"]),
            str(t["text_muted"]),
            str(t["text_primary"]),
            str(t["btn_hover"]),
            str(t["btn_active"]),
        )
        self.console_text.configure(bg=str(t["console_bg"]), fg=str(t["console_fg"]))
        self.console_text.tag_configure(
            "prompt_err", foreground=str(t["prompt_err"]), font=(self.console_text.cget("font"), 10, "bold")
        )
        self.console_text.tag_configure(
            "prompt_ok", foreground=str(t["prompt_ok"]), font=(self.console_text.cget("font"), 10, "bold")
        )
        self.console_text.tag_configure(
            "prompt_info", foreground=str(t["prompt_info"]), font=(self.console_text.cget("font"), 10, "bold")
        )

        self.editor.text.tag_configure("compile_anim", background=str(t["anim_line_bg"]))
        self.editor.apply_theme(self._theme)
        self.highlighter.apply_theme(self._theme)
        apply_windows_titlebar(self.root, self._theme)

        if self._analysis_win is not None and self._analysis_win.winfo_exists():
            self._analysis_win.apply_theme(self._theme)
        if self._settings_win is not None and self._settings_win.winfo_exists():
            self._settings_win.apply_theme(self._theme)
        if self._dcl_win is not None and self._dcl_win.winfo_exists():
            self._dcl_win.apply_theme(self._theme)

    def toggle_theme(self) -> None:
        new_theme = "dark" if self._theme == "light" else "light"
        core.save_config_option("THEME", new_theme)
        self._apply_theme(new_theme)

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
        if key in RUN_KEYS:
            self.action_run_compiler()
            return "break"
        if key in SIDEBAR_KEYS:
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
            gen_module = self.lang_map.get(self.selected_lang, core.DEFAULT_GEN_MODULE)
            ext = get_pkg_file_ext(gen_module)
            rel = f"untitled{ext}"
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
            if p.name.startswith(("_analysis_", "_run_temp")):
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
        self._close_popup()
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

        gen_module = self.lang_map.get(self.selected_lang, core.DEFAULT_GEN_MODULE)
        ext = get_pkg_file_ext(gen_module)
        has_target = self._selected_entry() is not None
        items = [
            (f"New {ext} File", self.action_new),
            ("New Folder", self.action_new_folder),
            (None, None),
            ("Rename", self.action_rename_entry if has_target else None),
            ("Delete", self.action_delete_entry if has_target else None),
        ]
        popup = BorderlessPopup(self.root, items, theme=self._theme, min_width=130)
        self._active_popup = popup
        popup.show_at(event.x_root, event.y_root)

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
        self._apply_hl_for_editor(content)
        self._update_title()
        self._log(f"Opened {self._rel_path(path)}", kind="info")
        self.editor.focus_text()

    def action_new_folder(self) -> None:
        folder_name = simpledialog.askstring("New Folder", "Folder name:", parent=self.root)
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
        new_name = simpledialog.askstring("Rename", "New name:", initialvalue=target.name, parent=self.root)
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
        rel_sub = None
        if self.current is not None and target.is_dir():
            try:
                rel_sub = self.current.relative_to(target)
                was_inside = True
            except ValueError:
                pass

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
            self._apply_hl_for_editor(starter)
            self._update_title()

        self._refresh_files()
        self._log(f"Deleted: {target.name}", kind="ok")

    def _new_file(self, initial: bool = False) -> None:
        if not initial and not self._confirm_discard():
            return
        self.current = None
        starter = getattr(core, "STARTER", "")
        self.editor.set_text(starter)
        self._apply_hl_for_editor(starter)
        self._refresh_files()
        self._update_title()
        if not initial:
            gen_module = self.lang_map.get(self.selected_lang, core.DEFAULT_GEN_MODULE)
            ext = get_pkg_file_ext(gen_module)
            self._log(f"New {ext} file (unsaved)", kind="info")
        self.editor.focus_text()

    def action_new(self) -> None:
        self._new_file()

    def action_save(self) -> bool:
        if self.current is None:
            gen_module = self.lang_map.get(self.selected_lang, core.DEFAULT_GEN_MODULE)
            ext = get_pkg_file_ext(gen_module)
            name = simpledialog.askstring("Save", f"File name ({ext}):", initialvalue=f"program{ext}", parent=self.root)
            if not name:
                return False
            p = Path(name)
            if not p.suffix:
                p = p.with_suffix(ext)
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
        self._apply_hl_for_editor(content)
        self._refresh_files()
        self._update_title()
        self._log(f"Saved: {self._rel_path(target)}", kind="ok")
        return True

    def _create_transpiler(self):
        gen_module = self.lang_map.get(self.selected_lang, core.DEFAULT_GEN_MODULE)
        sclt = load_lang_subpackage(gen_module, "parser")
        transpiler_cls = getattr(sclt, "SCLTTranspiler")
        try:
            return transpiler_cls(gen_module=gen_module, lang=self.ui_lang)
        except TypeError:
            try:
                return transpiler_cls(gen_module=gen_module)
            except TypeError:
                return transpiler_cls()

    def action_check(self) -> None:
        if self._compiling or self._running_external:
            return
        self._reload_config()

        source_code = self.editor.get_text()

        # Подсветка по содержимому — видно, что распознано (DSL или C++)
        self._apply_hl_for_editor(source_code)

        lines = source_code.splitlines()
        total_lines = max(len(lines), 1)

        self.editor.clear_error()
        self._compiling = True
        self.editor.text.configure(state="disabled")

        check_ok = True
        err_msg = ""
        err_line: int | None = None
        ai_tasks = 0

        try:
            transpiler = self._create_transpiler()
            transpiler.transpile(source_code)
            ai_tasks = getattr(transpiler, "ai_tasks_count", 0)
        except Exception as exc:
            check_ok = False
            err_msg = str(exc)
            err_line = extract_error_line(err_msg)

        stop_line = min(err_line, total_lines) if (not check_ok and err_line and err_line > 0) else total_lines
        stop_line = max(stop_line, 1)
        delay = max(10, min(32, 480 // stop_line))

        def scan(idx: int) -> None:
            if not self._compiling:
                return
            if idx < stop_line:
                line_no = idx + 1
                self.editor.text.configure(state="normal")
                self.editor.text.tag_remove("compile_anim", "1.0", "end")
                self.editor.text.tag_add("compile_anim", f"{line_no}.0", f"{line_no}.end+1c")
                self.editor.text.see(f"{line_no}.0")
                self.editor.text.configure(state="disabled")

                prog_txt = (
                    f"Проверка ({self.selected_lang}): строка {line_no}/{stop_line}..."
                    if self.ui_lang == "ru"
                    else f"Checking ({self.selected_lang}): line {line_no}/{stop_line}..."
                )
                self._log(prog_txt, kind="info")
                self.root.after(delay, lambda: scan(idx + 1))
            else:
                self.editor.text.configure(state="normal")
                self.editor.text.tag_remove("compile_anim", "1.0", "end")
                self._compiling = False

                if check_ok:
                    self.editor.clear_error()
                    ok_txt = (
                        f"Синтаксис и память OK • AI задач: {ai_tasks}"
                        if self.ui_lang == "ru"
                        else f"Syntax & memory OK • AI tasks: {ai_tasks}"
                    )
                    self._log(ok_txt, kind="ok")
                else:
                    if err_line is not None:
                        self.editor.show_error(err_line)
                    self._log(err_msg, kind="err")

        scan(0)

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
        was_undo = bool(self.editor.text.cget("undo"))

        def step(idx: int) -> None:
            if not self._compiling:
                return
            if idx < total_steps:
                head = dst_lines[: idx + 1]
                tail = src_lines[idx + 1 :]
                merged = "\n".join(head + tail)

                self.editor.text.configure(state="normal", undo=False)
                self.editor.text.delete("1.0", "end")
                self.editor.text.insert("1.0", merged)
                self.editor.text.tag_remove("compile_anim", "1.0", "end")
                line_no = idx + 1
                self.editor.text.tag_add("compile_anim", f"{line_no}.0", f"{line_no}.end+1c")
                self.editor.text.see(f"{line_no}.0")
                self.editor.text.configure(state="disabled")

                self.root.after(delay, lambda: step(idx + 1))
            else:
                self.editor.text.configure(state="normal", undo=False)
                self.editor.text.tag_remove("compile_anim", "1.0", "end")
                self.editor.text.delete("1.0", "end")
                self.editor.text.insert("1.0", source_code)

                self.editor.text.configure(undo=was_undo)
                if was_undo:
                    self.editor.text.edit_separator()
                self.editor.text.delete("1.0", "end")
                self.editor.text.insert("1.0", target_code)
                if was_undo:
                    self.editor.text.edit_separator()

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
        if self._compiling or self._running_external:
            return

        self._reload_config()
        source_code = self.editor.get_text()

        # Подсветка по содержимому — видно, что распознано (DSL или C++)
        self._apply_hl_for_editor(source_code)

        self.editor.clear_error()
        self._compiling = True
        self.editor.text.configure(state="disabled")
        self._log(f"Compiling ({self.selected_lang}) line by line...", kind="info")

        name = self.current.stem if self.current else "program"
        gen_module = self.lang_map.get(self.selected_lang, core.DEFAULT_GEN_MODULE)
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
        if self._compiling or self._running_external:
            return

        self._reload_config()
        source_code = self.editor.get_text()

        # Подсветка по содержимому — видно, что распознано (DSL или C++)
        self._apply_hl_for_editor(source_code)

        self.editor.clear_error()

        is_valid_dsl_code, _ = self._dsl_validator()
        if is_valid_dsl_code(source_code):
            is_ru = self.ui_lang == "ru"
            err_msg = (
                "Текущий код уже на SCLT DSL — декомпилировать нечего. "
                "Откройте скомпилированный C++ или нажмите Comp для перевода DSL → C++."
                if is_ru
                else "Current code is already SCLT DSL — nothing to decompile. "
                     "Open compiled C++ or press Comp to translate DSL → C++."
            )
            self._log(err_msg, kind="err")
            return

        self._compiling = True
        self.editor.text.configure(state="disabled")
        self._log("Decompiling line by line...", kind="info")

        try:
            gen_module = self.lang_map.get(self.selected_lang, core.DEFAULT_GEN_MODULE)
            scltd = load_lang_subpackage(gen_module, "decompiler")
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
            self._animate_error_and_rollback(source_code, err_msg, extract_error_line(err_msg))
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
            was_undo = bool(self.editor.text.cget("undo"))
            self.editor.text.configure(state="normal", undo=False)
            self.editor.text.delete("1.0", "end")
            self.editor.text.insert("1.0", backup_code)
            self.editor.text.configure(undo=was_undo)
            self.highlighter.refresh()
            self._compiling = False
            self._update_title()
            self._log(f"{err_msg} (changes rolled back)", kind="err")

        scan(0)

    def action_Analysis(self) -> None:
        self._close_popup()
        self._reload_config()
        gen_module = self.lang_map.get(self.selected_lang, core.DEFAULT_GEN_MODULE)
        if self._analysis_win is not None and self._analysis_win.winfo_exists():
            self._analysis_win.set_context(gen_module, self.ui_lang, lang_alias=self.selected_lang)
            self._analysis_win.lift()
            self._analysis_win.focus_force()
            return
        self._analysis_win = AnalysisWindow(
            self.root,
            theme=self._theme,
            gen_module=gen_module,
            ui_lang=self.ui_lang,
            app=self,
        )

    def _on_close(self) -> None:
        self._close_popup()
        if self._dcl_win is not None and self._dcl_win.winfo_exists():
            self._dcl_win.stop_simulation()
        if self._confirm_discard():
            self.root.destroy()