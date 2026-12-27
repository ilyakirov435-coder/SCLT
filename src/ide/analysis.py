from __future__ import annotations

import importlib
from pathlib import Path
import re
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog

import core
from .editor import CodeEditor
from .window import (
    APP_THEMES,
    BorderlessPopup,
    FONTS,
    MinimalButton,
    RUN_KEYS,
    SAVE_KEYS,
    apply_window_icon,
    apply_windows_titlebar,
    ensure_runtime_sys_path,
)


def _extract_error_line(err_msg: str) -> int | None:
    m = re.search(r"(?:[Сс]трок[ае]|[Ll]ine)\s+(\d+)", err_msg)
    if m:
        return int(m.group(1))
    return None


def _clean_pkg_name(gen_module: str) -> str:
    pkg = gen_module.strip()
    if pkg.endswith(".py"):
        pkg = pkg[:-3]
    return pkg or "genCpp"


def _get_writable_config_path() -> Path:
    app_ide_cfg = core.get_app_dir() / "ide" / "config.txt"
    if app_ide_cfg.exists():
        return app_ide_cfg
    local_cfg = Path(__file__).resolve().parent / "config.txt"
    if local_cfg.exists() and not getattr(sys, "frozen", False):
        return local_cfg
    return app_ide_cfg


def _load_compilers_config() -> dict[str, str]:
    compilers: dict[str, str] = {}
    candidates = [
        core.get_app_dir() / "ide" / "compilers.txt",
        Path(__file__).resolve().parent / "compilers.txt",
        core.get_bundle_dir() / "ide" / "compilers.txt",
    ]
    for cfg_path in candidates:
        if cfg_path.is_file():
            try:
                for raw in cfg_path.read_text(encoding="utf-8").splitlines():
                    line = raw.strip()
                    if not line or line.startswith(("#", "//")) or "=" not in line:
                        continue
                    pkg, exe_path = line.split("=", 1)
                    pkg = _clean_pkg_name(pkg)
                    exe_path = exe_path.strip().strip('"')
                    if pkg and exe_path:
                        compilers[pkg] = exe_path
                return compilers
            except OSError:
                pass
    return compilers


def _read_pkg_ext(pkg_dir: Path) -> str | None:
    for fname in ("config", "config.txt", "manifest.txt"):
        cfg = pkg_dir / fname
        if not cfg.is_file():
            continue
        try:
            raw = cfg.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for line in raw.splitlines():
            s = line.strip()
            if not s or s.startswith(("#", "//")):
                continue
            if s.endswith(";"):
                s = s[:-1].strip()
            if ":" in s:
                k, v = s.split(":", 1)
            elif "=" in s:
                k, v = s.split("=", 1)
            else:
                continue
            k = k.strip().lower()
            v = v.strip().strip('"').strip("'")
            if k in ("file", "ext", "extension") and v:
                return v if v.startswith(".") else f".{v}"
    return None


def _get_pkg_file_ext(gen_module: str) -> str:
    if hasattr(core, "get_lang_meta"):
        _, ext = core.get_lang_meta(gen_module)
        if ext:
            return ext
    pkg = _clean_pkg_name(gen_module)
    for base in (core.get_app_dir(), Path(__file__).resolve().parent.parent, core.get_bundle_dir()):
        ext = _read_pkg_ext(base / "langs" / pkg)
        if ext:
            return ext
    return ".cpp"


def _load_lang_subpackage(gen_module: str, role: str):
    ensure_runtime_sys_path()
    pkg = _clean_pkg_name(gen_module)
    for mod_path in (f"langs.{pkg}.lang.{role}", f"langs.{pkg}.{role}", f"langs.{pkg}"):
        try:
            return importlib.import_module(mod_path)
        except ImportError:
            continue
    raise ImportError(f"Module '{role}' not found in package 'langs.{pkg}'.")


def _create_syntax_highlighter(gen_module: str, text_widget: tk.Text, theme: str):
    ensure_runtime_sys_path()
    pkg = _clean_pkg_name(gen_module)
    for mod_path in (
        f"langs.{pkg}.lang.highlighter",
        f"langs.{pkg}.highlighter",
        f"langs.{pkg}",
        "ide.highlighter",
    ):
        try:
            mod = importlib.import_module(mod_path)
            cls = getattr(mod, "SyntaxHighlighter", None)
            if cls is not None:
                return cls(text_widget, theme=theme)
        except ImportError:
            continue
    raise ImportError(f"SyntaxHighlighter not found in 'langs.{pkg}'.")


class AnalysisWindow(tk.Toplevel):
    """Окно анализа: сверху Analysis/Prompt/Clear/Run/Settings/Lang/Theme, у панелей свои Run/Load, Comp/Decomp слева."""

    def __init__(
        self,
        master: tk.Tk,
        theme: str = "light",
        gen_module: str = "genCpp",
        ui_lang: str = "eng",
        app=None,
    ) -> None:
        super().__init__(master)
        self._app = app
        self._theme = theme
        self._gen_module = gen_module
        self._ui_lang = ui_lang
        self._analyzing = False
        self._compiling = False
        self._running_external = False
        self._active_popup: BorderlessPopup | None = None
        self._toolbar_buttons: list[MinimalButton] = []
        self._pane_buttons: list[MinimalButton] = []

        self.title("SCLT — Analysis")
        self.geometry("1160x740")
        self.minsize(840, 520)
        self.transient(master)
        apply_window_icon(self)

        ui_font = FONTS["ui"]
        bold_font = FONTS["ui_bold"]
        small_font = FONTS["ui_small"]
        mono_font = FONTS["mono"]

        # =================================================================
        # ВЕРХНЯЯ ПАНЕЛЬ (БЕЗ files, New, Save; Analysis = запуск сверки; Run = компилятор)
        # =================================================================
        self.toolbar = tk.Frame(self, height=40)
        self.toolbar.pack(side="top", fill="x")

        # Левая группа: Analysis (запуск анализатора), Prompt, Clear
        self.btn_analysis_run = MinimalButton(
            self.toolbar, "Analysis", self._run_inspector, font=bold_font
        )
        self.btn_analysis_run.pack(side="left", padx=(14, 2), pady=6)
        self._toolbar_buttons.append(self.btn_analysis_run)

        self.prompt_btn = MinimalButton(self.toolbar, "Prompt", self._show_prompt_menu, font=ui_font)
        self.prompt_btn.pack(side="left", padx=2, pady=6)
        self._toolbar_buttons.append(self.prompt_btn)

        btn_clear = MinimalButton(self.toolbar, "Clear", self._clear_log, font=ui_font)
        btn_clear.pack(side="left", padx=2, pady=6)
        self._toolbar_buttons.append(btn_clear)

        # Правая группа: Run (внешний компилятор) -> Settings -> lang -> Theme -> курсор
        self.theme_btn = MinimalButton(
            self.toolbar,
            "Light" if theme == "light" else "Dark",
            self._toggle_theme,
            font=ui_font,
        )
        self.theme_btn.pack(side="right", padx=(2, 16), pady=6)
        self._toolbar_buttons.append(self.theme_btn)

        cur_lang_alias = (
            getattr(self._app, "selected_lang", _clean_pkg_name(gen_module))
            if self._app is not None
            else _clean_pkg_name(gen_module)
        )
        self.lang_btn = MinimalButton(self.toolbar, cur_lang_alias, self._show_lang_menu, font=ui_font)
        self.lang_btn.pack(side="right", padx=2, pady=6)
        self._toolbar_buttons.append(self.lang_btn)

        self.settings_btn = MinimalButton(self.toolbar, "Settings", self._action_settings, font=ui_font)
        self.settings_btn.pack(side="right", padx=2, pady=6)
        self._toolbar_buttons.append(self.settings_btn)

        self.run_btn = MinimalButton(
            self.toolbar,
            "Run",
            lambda: self._run_compiler_for_editor(self._active_editor(), "active"),
            font=bold_font,
        )
        self.run_btn.pack(side="right", padx=2, pady=6)
        self._toolbar_buttons.append(self.run_btn)

        self.cursor_lbl = tk.Label(self.toolbar, text="Ln 1, Col 0", font=small_font)
        self.cursor_lbl.pack(side="right", padx=10)

        self.top_sep = tk.Frame(self, height=1)
        self.top_sep.pack(side="top", fill="x")

        # =================================================================
        # НИЖНЯЯ КОНСОЛЬ ВЫВОДА
        # =================================================================
        self.console = tk.Frame(self, height=180)
        self.console.pack(side="bottom", fill="x")
        self.console.pack_propagate(False)

        console_top = tk.Frame(self.console, height=28)
        console_top.pack(side="top", fill="x")
        self.console_top = console_top

        hint_text = (
            "Сверка input cpp и output cpp  •  F5 / Analysis — построчная проверка  •  Ctrl+R / Run — компилятор"
            if self._ui_lang == "ru"
            else "Compare input cpp and output cpp  •  F5 / Analysis — line-by-line check  •  Ctrl+R / Run — compiler"
        )
        self.hint_lbl = tk.Label(console_top, text=hint_text, font=small_font)
        self.hint_lbl.pack(side="left", padx=14, pady=3)

        self.copy_btn = MinimalButton(console_top, "Copy", self._copy_log, font=small_font)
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

        # =================================================================
        # ДВЕ ПАНЕЛИ РЕДАКТОРОВ (INPUT / OUTPUT)
        # =================================================================
        self.panes = tk.Frame(self)
        self.panes.pack(side="top", fill="both", expand=True)
        self.panes.columnconfigure(0, weight=1, uniform="cpp_col")
        self.panes.columnconfigure(1, weight=1, uniform="cpp_col")
        self.panes.rowconfigure(0, weight=1)

        # Левая панель: input cpp (Comp, Decomp, Run, Load)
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
        btn_load_in.pack(side="right", padx=(2, 8), pady=3)
        self._pane_buttons.append(btn_load_in)

        btn_run_in = MinimalButton(
            self.left_head,
            "Run",
            lambda: self._run_compiler_for_editor(self.input_editor, "input"),
            font=bold_font,
        )
        btn_run_in.pack(side="right", padx=2, pady=3)
        self._pane_buttons.append(btn_run_in)

        btn_decomp_in = MinimalButton(
            self.left_head,
            "Decomp",
            self._action_decomp_left,
            font=ui_font,
        )
        btn_decomp_in.pack(side="right", padx=2, pady=3)
        self._pane_buttons.append(btn_decomp_in)

        btn_comp_in = MinimalButton(
            self.left_head,
            "Comp",
            self._action_comp_left,
            font=ui_font,
        )
        btn_comp_in.pack(side="right", padx=2, pady=3)
        self._pane_buttons.append(btn_comp_in)

        self.input_editor = CodeEditor(self.left_panel, theme=theme)
        self.input_editor.pack(side="top", fill="both", expand=True)
        self.input_hl = _create_syntax_highlighter(self._gen_module, self.input_editor.text, theme=theme)
        self.input_hl.set_mode("cpp")
        self.input_editor.set_listener(lambda: self._on_pane_edit(self.input_editor, self.input_hl))

        # Правая панель: output cpp (только Run и Load)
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
        btn_load_out.pack(side="right", padx=(2, 8), pady=3)
        self._pane_buttons.append(btn_load_out)

        btn_run_out = MinimalButton(
            self.right_head,
            "Run",
            lambda: self._run_compiler_for_editor(self.output_editor, "output"),
            font=bold_font,
        )
        btn_run_out.pack(side="right", padx=2, pady=3)
        self._pane_buttons.append(btn_run_out)

        self.output_editor = CodeEditor(self.right_panel, theme=theme)
        self.output_editor.pack(side="top", fill="both", expand=True)
        self.output_hl = _create_syntax_highlighter(self._gen_module, self.output_editor.text, theme=theme)
        self.output_hl.set_mode("cpp")
        self.output_editor.set_listener(lambda: self._on_pane_edit(self.output_editor, self.output_hl))

        self._bind_keys()
        self.apply_theme(theme)
        self.after(20, lambda: apply_windows_titlebar(self, self._theme))

        init_msg = (
            "Загрузите или вставьте код и нажмите Analysis (F5) для сверки или Run (Ctrl+R) для компиляции"
            if self._ui_lang == "ru"
            else "Load or paste code and click Analysis (F5) to compare or Run (Ctrl+R) to compile"
        )
        self._write_log(init_msg, kind="info")

    # =====================================================================
    # ГОРЯЧИЕ КЛАВИШИ И ВСПОМОГАТЕЛЬНЫЕ МЕТОДЫ
    # =====================================================================
    def _bind_keys(self) -> None:
        self.bind("<F5>", lambda _e: self._run_inspector())
        self.bind("<Control-KeyPress>", self._ctrl_key)

    def _ctrl_key(self, event):
        key = event.keysym.lower()
        if key in RUN_KEYS:
            self._run_compiler_for_editor(self._active_editor(), "active")
            return "break"
        if key in SAVE_KEYS:
            target_ed = self._active_editor()
            label = "output" if target_ed is self.output_editor else "input"
            self._save_pane_file(target_ed, label)
            return "break"
        return None

    def _close_popup(self) -> None:
        if self._active_popup is not None:
            self._active_popup.close()
            self._active_popup = None

    def _on_pane_edit(self, editor: CodeEditor, hl) -> None:
        if self._analyzing or self._compiling:
            return
        hl.schedule()
        line, col = editor.get_cursor_pos()
        self.cursor_lbl.configure(text=f"Ln {line}, Col {col}")

    def _active_editor(self) -> CodeEditor:
        focused = self.focus_get()
        if focused is self.output_editor.text:
            return self.output_editor
        return self.input_editor

    def _save_pane_file(self, editor: CodeEditor, label: str) -> None:
        initial_dir = core.ensure_total()
        title = f"Сохранить {label} cpp" if self._ui_lang == "ru" else f"Save {label} cpp"
        file_path = filedialog.asksaveasfilename(
            parent=self,
            title=title,
            initialdir=str(initial_dir),
            initialfile=f"{label}.cpp",
            defaultextension=".cpp",
            filetypes=[("C++ files", "*.cpp *.hpp *.h"), ("All files", "*.*")],
        )
        if not file_path:
            return
        try:
            Path(file_path).write_text(editor.get_text(), encoding="utf-8")
            editor.mark_clean()
            ok_msg = (
                f"Сохранено: {Path(file_path).name}"
                if self._ui_lang == "ru"
                else f"Saved: {Path(file_path).name}"
            )
            self._write_log(ok_msg, kind="ok")
        except OSError as exc:
            err_lbl = "Ошибка сохранения" if self._ui_lang == "ru" else "Save error"
            self._write_log(f"{err_lbl}: {exc}", kind="err")

    # =====================================================================
    # ЗАПУСК ВНЕШНЕГО КОМПИЛЯТОРА (КАК В RED.PY)
    # =====================================================================
    def _run_compiler_for_editor(self, editor: CodeEditor, pane_tag: str) -> None:
        if self._analyzing or self._compiling or self._running_external:
            return

        if self._app is not None:
            self._app._reload_config()
            self._gen_module = self._app.lang_map.get(self._app.selected_lang, self._gen_module)
            self._ui_lang = self._app.ui_lang

        pkg = _clean_pkg_name(self._gen_module)
        compilers = _load_compilers_config()
        compiler_exe = compilers.get(pkg, "").strip()
        is_ru = self._ui_lang == "ru"
        lang_label = (
            getattr(self._app, "selected_lang", pkg)
            if self._app is not None
            else pkg
        )

        if not compiler_exe:
            msg = (
                f"Компилятор для '{lang_label}' ({pkg}) не подключён. Укажите его в Settings."
                if is_ru
                else f"Compiler for '{lang_label}' ({pkg}) is not linked. Link it in Settings."
            )
            self._write_log(msg, kind="err")
            if self._app is not None:
                self._app.action_settings()
            return

        compiler_path = Path(compiler_exe)
        if not compiler_path.is_file():
            msg = (
                f"Файл компилятора не найден: {compiler_exe}"
                if is_ru
                else f"Compiler executable not found: {compiler_exe}"
            )
            self._write_log(msg, kind="err")
            return

        ext = _get_pkg_file_ext(pkg)
        total_dir = Path(core.ensure_total()).resolve()
        total_dir.mkdir(parents=True, exist_ok=True)
        side_name = "output" if editor is self.output_editor else "input"
        src_path = total_dir / f"_analysis_run_{side_name}{ext}"

        try:
            src_path.write_text(editor.get_text(), encoding="utf-8")
        except OSError as exc:
            self._write_log(f"Write error: {exc}", kind="err")
            return

        self._running_external = True
        start_msg = (
            f"Компиляция [{side_name}] ({lang_label}): {compiler_path.name} {src_path.name}..."
            if is_ru
            else f"Compiling [{side_name}] ({lang_label}): {compiler_path.name} {src_path.name}..."
        )
        self._write_log(start_msg, kind="info")

        def worker() -> None:
            comp_name = compiler_path.stem.lower()
            is_interpreter = any(
                k in comp_name
                for k in ("python", "pypy", "node", "lua", "ruby", "php", "perl", "pwsh", "powershell")
            )
            out_bin: Path | None = None

            if is_interpreter:
                cmd = [str(compiler_path), str(src_path)]
            else:
                out_suffix = ".exe" if sys.platform == "win32" else ".out"
                out_bin = src_path.with_suffix(out_suffix)
                cmd = [str(compiler_path), str(src_path), "-o", str(out_bin)]

            creationflags = 0x08000000 if sys.platform == "win32" else 0
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=str(src_path.parent),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=30,
                    creationflags=creationflags,
                )
            except Exception as exc:
                self.after(0, lambda: self._finish_external_run(False, str(exc)))
                return

            if proc.returncode != 0:
                err_out = (proc.stderr or proc.stdout or f"Exit code {proc.returncode}").strip()
                self.after(0, lambda: self._finish_external_run(False, err_out))
                return

            if out_bin is not None and out_bin.is_file():
                try:
                    run_proc = subprocess.run(
                        [str(out_bin)],
                        cwd=str(src_path.parent),
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=15,
                        creationflags=creationflags,
                    )
                    output_parts = []
                    if proc.stderr.strip():
                        output_parts.append(proc.stderr.strip())
                    if run_proc.stdout.strip():
                        output_parts.append(run_proc.stdout.strip())
                    if run_proc.stderr.strip():
                        output_parts.append(run_proc.stderr.strip())
                    combined = (
                        "\n".join(output_parts)
                        if output_parts
                        else f"Built & exited with code {run_proc.returncode}"
                    )
                    self.after(0, lambda: self._finish_external_run(run_proc.returncode == 0, combined))
                except Exception as exc:
                    self.after(0, lambda: self._finish_external_run(False, f"Run error: {exc}"))
            else:
                out_txt = (proc.stdout or proc.stderr or "Done (exit code 0)").strip()
                self.after(0, lambda: self._finish_external_run(True, out_txt))

        threading.Thread(target=worker, daemon=True).start()

    def _finish_external_run(self, ok: bool, output: str) -> None:
        self._running_external = False
        self._write_log(output, kind="ok" if ok else "err")

    # =====================================================================
    # ПОСТРОЧНАЯ АНИМАЦИЯ ДЛЯ COMP / DECOMP ЛЕВОГО ПОЛЯ (INPUT CPP)
    # =====================================================================
    def _animate_left_in_place(
        self,
        source_code: str,
        target_code: str,
        finish_msg: str,
        hl_mode: str = "cpp",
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

                self.input_editor.text.configure(state="normal")
                self.input_editor.text.delete("1.0", "end")
                self.input_editor.text.insert("1.0", merged)
                self.input_editor.text.tag_remove("compile_anim", "1.0", "end")
                line_no = idx + 1
                self.input_editor.text.tag_add("compile_anim", f"{line_no}.0", f"{line_no}.end+1c")
                self.input_editor.text.see(f"{line_no}.0")
                self.input_editor.text.configure(state="disabled")

                self.after(delay, lambda: step(idx + 1))
            else:
                self.input_editor.text.configure(state="normal")
                self.input_editor.text.tag_remove("compile_anim", "1.0", "end")
                self.input_editor.text.delete("1.0", "end")
                self.input_editor.text.insert("1.0", target_code)
                self.input_hl.set_mode(hl_mode)
                self.input_hl.refresh()
                self._compiling = False
                self._write_log(finish_msg, kind="ok")

        step(0)

    def _animate_left_error_and_rollback(
        self,
        backup_code: str,
        err_msg: str,
        err_line: int | None,
    ) -> None:
        src_lines = backup_code.splitlines()
        stop_line = min(err_line, len(src_lines)) if err_line and err_line > 0 else len(src_lines)
        stop_line = max(stop_line, 1)
        delay = max(12, min(40, 450 // stop_line))

        def scan(idx: int) -> None:
            if not self._compiling:
                return
            if idx < stop_line:
                self.input_editor.text.configure(state="normal")
                self.input_editor.text.tag_remove("compile_anim", "1.0", "end")
                line_no = idx + 1
                self.input_editor.text.tag_add("compile_anim", f"{line_no}.0", f"{line_no}.end+1c")
                self.input_editor.text.see(f"{line_no}.0")
                self.input_editor.text.configure(state="disabled")
                self.after(delay, lambda: scan(idx + 1))
            else:
                self.input_editor.text.configure(state="normal")
                self.input_editor.text.tag_remove("compile_anim", "1.0", "end")
                if err_line is not None:
                    self.input_editor.show_error(err_line)
                rollback_note = (
                    f"{err_msg} — откат изменений..."
                    if self._ui_lang == "ru"
                    else f"{err_msg} — rolling back..."
                )
                self._write_log(rollback_note, kind="err")
                self.input_editor.text.configure(state="disabled")
                self.after(850, finish_rollback)

        def finish_rollback() -> None:
            self.input_editor.text.configure(state="normal")
            self.input_editor.text.delete("1.0", "end")
            self.input_editor.text.insert("1.0", backup_code)
            self.input_hl.refresh()
            self._compiling = False
            done_note = (
                f"{err_msg} (изменения отменены)"
                if self._ui_lang == "ru"
                else f"{err_msg} (changes rolled back)"
            )
            self._write_log(done_note, kind="err")

        scan(0)

    def _action_comp_left(self) -> None:
        """Построчно компилирует код из левого поля (input) с анимацией."""
        if self._analyzing or self._compiling or self._running_external:
            return
        if self._app is not None:
            self._app._reload_config()
            self._gen_module = self._app.lang_map.get(self._app.selected_lang, self._gen_module)
            self._ui_lang = self._app.ui_lang

        source_code = self.input_editor.get_text()
        if not source_code.strip():
            self._write_log(
                "Левое поле (input) пустое" if self._ui_lang == "ru" else "Left pane (input) is empty",
                kind="err",
            )
            return

        self.input_editor.clear_error()
        self._compiling = True
        self.input_editor.text.configure(state="disabled")
        lang_label = getattr(self._app, "selected_lang", self._gen_module) if self._app is not None else self._gen_module
        start_msg = (
            f"Построчная компиляция ({lang_label})..."
            if self._ui_lang == "ru"
            else f"Compiling ({lang_label}) line by line..."
        )
        self._write_log(start_msg, kind="info")

        try:
            result = core.compile_sclt(
                source_code,
                name="analysis_input",
                root=self,
                target_path=None,
                gen_module=self._gen_module,
                lang=self._ui_lang,
            )
        except TypeError:
            result = core.compile_sclt(
                source_code,
                name="analysis_input",
                root=self,
                target_path=None,
                gen_module=self._gen_module,
            )

        if not result.ok:
            self._animate_left_error_and_rollback(
                source_code,
                result.error or "Transpilation error",
                getattr(result, "error_line", None),
            )
            return

        msg = (
            f"Левое поле скомпилировано [{lang_label}] • AI задач: {result.tasks}"
            if self._ui_lang == "ru"
            else f"Left pane compiled [{lang_label}] • AI tasks: {result.tasks}"
        )
        self._animate_left_in_place(source_code, result.cpp, msg, hl_mode="cpp")

    def _action_decomp_left(self) -> None:
        """Построчно декомпилирует код в левом поле (input) обратно в DSL с анимацией."""
        if self._analyzing or self._compiling or self._running_external:
            return
        if self._app is not None:
            self._app._reload_config()
            self._gen_module = self._app.lang_map.get(self._app.selected_lang, self._gen_module)
            self._ui_lang = self._app.ui_lang

        cpp_code = self.input_editor.get_text()
        if not cpp_code.strip():
            self._write_log(
                "Левое поле (input) пустое" if self._ui_lang == "ru" else "Left pane (input) is empty",
                kind="err",
            )
            return

        self.input_editor.clear_error()
        self._compiling = True
        self.input_editor.text.configure(state="disabled")
        start_msg = (
            "Построчная декомпиляция..."
            if self._ui_lang == "ru"
            else "Decompiling line by line..."
        )
        self._write_log(start_msg, kind="info")

        try:
            scltd = _load_lang_subpackage(self._gen_module, "decompiler")
            decomp_cls = getattr(scltd, "SCLTDecompiler")
            try:
                decomp = decomp_cls(lang=self._ui_lang)
            except TypeError:
                decomp = decomp_cls()
            dsl_code = decomp.decompile(cpp_code)
            if not dsl_code.strip():
                raise SyntaxError(
                    "Не удалось восстановить DSL" if self._ui_lang == "ru" else "Failed to restore DSL"
                )
        except Exception as exc:
            err_msg = str(exc)
            self._animate_left_error_and_rollback(cpp_code, err_msg, _extract_error_line(err_msg))
            return

        msg = (
            "Левое поле декомпилировано в DSL"
            if self._ui_lang == "ru"
            else "Left pane decompiled to DSL"
        )
        self._animate_left_in_place(cpp_code, dsl_code, msg, hl_mode="sclt")

    # =====================================================================
    # МЕНЮ ВЕРХНЕЙ ПАНЕЛИ (Prompt, Lang, Settings, Theme)
    # =====================================================================
    def _show_prompt_menu(self) -> None:
        self._close_popup()
        if self._app is None:
            return
        items = [
            ("copy comp", lambda: self._copy_prompt("comp")),
            ("copy decomp", lambda: self._copy_prompt("decomp")),
        ]
        popup = BorderlessPopup(self, items, theme=self._theme, min_width=125)
        self._active_popup = popup
        x = self.prompt_btn.winfo_rootx()
        y = self.prompt_btn.winfo_rooty() + self.prompt_btn.winfo_height()
        popup.show_at(x, y)

    def _copy_prompt(self, kind: str) -> None:
        if self._app is not None:
            self._app._copy_prompt(kind)
            self._write_log(
                f"Промпт ({kind}) скопирован в буфер"
                if self._ui_lang == "ru"
                else f"Prompt ({kind}) copied to clipboard",
                kind="ok",
            )

    def _show_lang_menu(self) -> None:
        self._close_popup()
        if self._app is None:
            return
        items = [
            (lang_name, lambda l=lang_name: self._select_lang_from_popup(l))
            for lang_name in self._app.lang_map
        ]
        popup = BorderlessPopup(self, items, theme=self._theme, min_width=100)
        self._active_popup = popup
        x = self.lang_btn.winfo_rootx()
        y = self.lang_btn.winfo_rooty() + self.lang_btn.winfo_height()
        popup.show_at(x, y)

    def _select_lang_from_popup(self, lang_name: str) -> None:
        if self._app is not None:
            self._app._select_lang(lang_name)
        self.lang_btn.configure(text=lang_name)

    def _action_settings(self) -> None:
        self._close_popup()
        if self._app is not None:
            self._app.action_settings()

    def _toggle_theme(self) -> None:
        next_theme = "dark" if self._theme == "light" else "light"
        if self._app is not None:
            self._app._apply_theme(next_theme)
        else:
            self.apply_theme(next_theme)

    # =====================================================================
    # КОНТЕКСТ, ТЕМА И ЗАГРУЗКА ФАЙЛОВ
    # =====================================================================
    def set_context(self, gen_module: str, ui_lang: str, lang_alias: str | None = None) -> None:
        self._ui_lang = ui_lang
        if lang_alias:
            self.lang_btn.configure(text=lang_alias)
        self.hint_lbl.configure(
            text=(
                "Сверка input cpp и output cpp  •  F5 / Analysis — построчная проверка  •  Ctrl+R / Run — компилятор"
                if self._ui_lang == "ru"
                else "Compare input cpp and output cpp  •  F5 / Analysis — line-by-line check  •  Ctrl+R / Run — compiler"
            )
        )
        if self._gen_module != gen_module:
            self._gen_module = gen_module
            self.input_hl = _create_syntax_highlighter(gen_module, self.input_editor.text, theme=self._theme)
            self.input_hl.set_mode("cpp")
            self.input_editor.set_listener(lambda: self._on_pane_edit(self.input_editor, self.input_hl))
            self.input_hl.refresh()

            self.output_hl = _create_syntax_highlighter(gen_module, self.output_editor.text, theme=self._theme)
            self.output_hl.set_mode("cpp")
            self.output_editor.set_listener(lambda: self._on_pane_edit(self.output_editor, self.output_hl))
            self.output_hl.refresh()

    def apply_theme(self, theme: str) -> None:
        self._close_popup()
        self._theme = theme
        t = APP_THEMES[theme]
        self.theme_btn.configure(text="Light" if theme == "light" else "Dark")

        self.configure(bg=str(t["surface_bg"]))
        self.toolbar.configure(bg=str(t["toolbar_bg"]))
        self.cursor_lbl.configure(bg=str(t["toolbar_bg"]), fg=str(t["text_muted"]))
        self.top_sep.configure(bg=str(t["border"]))
        self.panes.configure(bg=str(t["border"]))

        for panel, head, lbl in (
            (self.left_panel, self.left_head, self.left_lbl),
            (self.right_panel, self.right_head, self.right_lbl),
        ):
            panel.configure(bg=str(t["surface_bg"]))
            head.configure(bg=str(t["sidebar_bg"]))
            lbl.configure(bg=str(t["sidebar_bg"]), fg=str(t["text_muted"]))

        self.console.configure(bg=str(t["console_bg"]))
        self.console_top.configure(bg=str(t["console_bg"]))
        self.hint_lbl.configure(bg=str(t["console_bg"]), fg=str(t["text_muted"]))
        self.log_text.configure(bg=str(t["console_bg"]), fg=str(t["console_fg"]))
        self.log_text.tag_configure("prompt_err", foreground=str(t["prompt_err"]))
        self.log_text.tag_configure("prompt_ok", foreground=str(t["prompt_ok"]))
        self.log_text.tag_configure("prompt_info", foreground=str(t["prompt_info"]))

        for btn in self._toolbar_buttons:
            btn.apply_colors(
                str(t["toolbar_bg"]),
                str(t["text_muted"]),
                str(t["text_primary"]),
                str(t["btn_hover"]),
                str(t["btn_active"]),
            )
        for btn in self._pane_buttons:
            btn.apply_colors(
                str(t["sidebar_bg"]),
                str(t["text_muted"]),
                str(t["text_primary"]),
                str(t["btn_hover"]),
                str(t["btn_active"]),
            )
        self.copy_btn.apply_colors(
            str(t["console_bg"]),
            str(t["text_muted"]),
            str(t["text_primary"]),
            str(t["btn_hover"]),
            str(t["btn_active"]),
        )

        self.input_editor.text.tag_configure("compile_anim", background=str(t["anim_line_bg"]))
        self.output_editor.text.tag_configure("compile_anim", background=str(t["anim_line_bg"]))

        self.input_editor.apply_theme(theme)
        self.input_hl.apply_theme(theme)
        self.output_editor.apply_theme(theme)
        self.output_hl.apply_theme(theme)
        apply_windows_titlebar(self, theme)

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
        if self._analyzing or self._compiling:
            return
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

    # =====================================================================
    # ПОСТРОЧНАЯ АНИМАЦИЯ ПРОВЕРКИ И ЗАПУСК ИНСПЕКТОРА (КНОПКА Analysis / F5)
    # =====================================================================
    def _run_inspector(self) -> None:
        if self._analyzing or self._compiling or self._running_external:
            return

        input_code = self.input_editor.get_text()
        output_code = self.output_editor.get_text()

        in_lines = max(len(input_code.splitlines()), 1)
        out_lines = max(len(output_code.splitlines()), 1)
        total_steps = max(in_lines, out_lines, 1)
        delay = max(10, min(30, 480 // total_steps))

        self._analyzing = True
        self.input_editor.clear_error()
        self.output_editor.clear_error()
        self.input_editor.text.configure(state="disabled")
        self.output_editor.text.configure(state="disabled")

        def scan(idx: int) -> None:
            if not self._analyzing:
                return
            if idx < total_steps:
                step_no = idx + 1

                if step_no <= in_lines:
                    self.input_editor.text.configure(state="normal")
                    self.input_editor.text.tag_remove("compile_anim", "1.0", "end")
                    self.input_editor.text.tag_add("compile_anim", f"{step_no}.0", f"{step_no}.end+1c")
                    self.input_editor.text.see(f"{step_no}.0")
                    self.input_editor.text.configure(state="disabled")

                if step_no <= out_lines:
                    self.output_editor.text.configure(state="normal")
                    self.output_editor.text.tag_remove("compile_anim", "1.0", "end")
                    self.output_editor.text.tag_add("compile_anim", f"{step_no}.0", f"{step_no}.end+1c")
                    self.output_editor.text.see(f"{step_no}.0")
                    self.output_editor.text.configure(state="disabled")

                prog_txt = (
                    f"Сверка кода ({self._gen_module}): строка {step_no}/{total_steps}..."
                    if self._ui_lang == "ru"
                    else f"Analyzing ({self._gen_module}): line {step_no}/{total_steps}..."
                )
                self._write_log(prog_txt, kind="info")
                self.after(delay, lambda: scan(idx + 1))
            else:
                self._finish_inspector(input_code, output_code)

        scan(0)

    def _finish_inspector(self, input_code: str, output_code: str) -> None:
        self.input_editor.text.configure(state="normal")
        self.output_editor.text.configure(state="normal")
        self.input_editor.text.tag_remove("compile_anim", "1.0", "end")
        self.output_editor.text.tag_remove("compile_anim", "1.0", "end")
        self._analyzing = False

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
