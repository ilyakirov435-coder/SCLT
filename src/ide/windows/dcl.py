from __future__ import annotations

import queue
import threading
import tkinter as tk
from typing import Callable

import core
from .editor import SlimScrollbar
from ..mine_ide import (
    APP_THEMES,
    FONTS,
    MinimalButton,
    apply_window_icon,
    apply_windows_titlebar,
    center_over_parent,
    load_dsl_simulator,
)


class DCLWindow(tk.Toplevel):
    """Интерактивное консольное окно DSL Command Line (DCL) для симуляции выполнения DSL."""

    def __init__(
        self,
        parent: tk.Misc,
        source_code: str = "",
        gen_module: str | None = None,
        theme: str = "light",
        ui_lang: str = "ru",
        on_error_line: Callable[[int | None], None] | None = None,
        **kwargs,
    ) -> None:
        super().__init__(parent)
        self._parent = parent
        resolved_source = (
            source_code
            or kwargs.get("source")
            or kwargs.get("code")
            or kwargs.get("dsl_code")
            or ""
        )
        self._source_code = str(resolved_source)
        self._gen_module = gen_module or kwargs.get("pkg") or core.DEFAULT_GEN_MODULE
        self._theme = "dark" if theme == "dark" else "light"
        self._ui_lang = "ru" if ui_lang == "ru" else "eng"
        self._on_error_line = on_error_line

        self._stop_event = threading.Event()
        self._input_queue: queue.Queue[str | None] = queue.Queue()
        self._waiting_input = False
        self._input_start_mark = "input_start"
        self._running = False

        self.title("DCL — DSL Command Line")
        self.geometry("620x400")
        self.minsize(440, 280)
        self.transient(parent.winfo_toplevel())
        apply_window_icon(self)

        self._build_ui()
        self.apply_theme(self._theme)
        center_over_parent(self, parent, 620, 400)

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(20, lambda: apply_windows_titlebar(self, self._theme))
        if self._source_code.strip():
            self.after(50, self._start_simulation)

    def run_simulation(
        self,
        source_code: str = "",
        gen_module: str | None = None,
        ui_lang: str | None = None,
        theme: str | None = None,
        **kwargs,
    ) -> None:
        """Запускает или перезапускает симуляцию DSL в окне DCL."""
        if self._running:
            self.stop_simulation()

        resolved_source = (
            source_code
            or kwargs.get("source")
            or kwargs.get("code")
            or kwargs.get("dsl_code")
            or self._source_code
        )
        self._source_code = str(resolved_source)
        if gen_module is not None:
            self._gen_module = gen_module
        elif "pkg" in kwargs and kwargs["pkg"]:
            self._gen_module = str(kwargs["pkg"])

        if ui_lang is not None:
            self._ui_lang = "ru" if ui_lang == "ru" else "eng"
        if theme is not None:
            self.apply_theme(theme)

        is_ru = self._ui_lang == "ru"
        self.status_lbl.configure(text="DCL • Выполнение..." if is_ru else "DCL • Running...")
        if self.output.get("1.0", "end-1c").strip():
            self._append_output("\n" + ("─" * 36) + "\n", tag="sys_info")
        self.after(30, self._start_simulation)

    def run_code(
        self,
        source_code: str,
        gen_module: str | None = None,
        ui_lang: str | None = None,
        theme: str | None = None,
    ) -> None:
        """Псевдоним для run_simulation."""
        self.run_simulation(
            source_code=source_code,
            gen_module=gen_module,
            ui_lang=ui_lang,
            theme=theme,
        )

    def _build_ui(self) -> None:
        is_ru = self._ui_lang == "ru"
        self.top_bar = tk.Frame(self, height=34)
        self.top_bar.pack(side="top", fill="x")
        self.top_bar.pack_propagate(False)

        self.status_lbl = tk.Label(
            self.top_bar,
            text="DCL • Выполнение..." if is_ru else "DCL • Running...",
            font=FONTS["ui_small_bold"],
            anchor="w",
        )
        self.status_lbl.pack(side="left", padx=12)

        self.clear_btn = MinimalButton(
            self.top_bar,
            "Clear",
            self.clear_console,
            font=FONTS["ui_small"],
            padx=10,
            pady=3,
        )
        self.clear_btn.pack(side="right", padx=(2, 10), pady=4)

        self.stop_btn = MinimalButton(
            self.top_bar,
            "Stop",
            self.stop_simulation,
            font=FONTS["ui_small"],
            padx=10,
            pady=3,
        )
        self.stop_btn.pack(side="right", padx=2, pady=4)

        self.sep = tk.Frame(self, height=1)
        self.sep.pack(side="top", fill="x")

        body = tk.Frame(self)
        body.pack(side="top", fill="both", expand=True)
        self._body = body

        self.output = tk.Text(
            body,
            font=FONTS["mono"],
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=14,
            pady=10,
            wrap="word",
            state="disabled",
            undo=False,
        )
        self.scrollbar = SlimScrollbar(body, orient="vertical", command=self.output.yview, thickness=7)
        self.output.configure(yscrollcommand=self.scrollbar.set)

        self.output.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")

        self.output.bind("<Return>", self._on_return_key)
        self.output.bind("<KP_Enter>", self._on_return_key)
        self.output.bind("<BackSpace>", self._on_backspace_key)
        self.output.bind("<KeyPress>", self._on_key_press)
        self.output.bind("<Control-c>", self._on_ctrl_c)
        self.output.bind("<Control-C>", self._on_ctrl_c)

    def apply_theme(self, theme: str) -> None:
        self._theme = "dark" if theme == "dark" else "light"
        t = APP_THEMES[self._theme]

        toolbar_bg = str(t["toolbar_bg"])
        console_bg = str(t["console_bg"])
        console_fg = str(t["console_fg"])
        text_primary = str(t["text_primary"])
        text_muted = str(t["text_muted"])
        border_col = str(t["border"])
        cursor_col = str(t.get("editor_insert", text_primary))
        select_bg = str(t["list_select_bg"])
        select_fg = str(t["list_select_fg"])

        self.configure(bg=console_bg)
        self._body.configure(bg=console_bg)
        self.top_bar.configure(bg=toolbar_bg)
        self.sep.configure(bg=border_col)
        self.status_lbl.configure(bg=toolbar_bg, fg=text_muted)

        for btn in (self.clear_btn, self.stop_btn):
            btn.apply_colors(
                toolbar_bg,
                text_muted,
                text_primary,
                str(t["btn_hover"]),
                str(t["btn_active"]),
            )

        self.output.configure(
            bg=console_bg,
            fg=console_fg,
            insertbackground=cursor_col,
            selectbackground=select_bg,
            selectforeground=select_fg,
        )
        self.scrollbar.apply_colors(
            console_bg,
            str(t["scroll_thumb"]),
            str(t["scroll_hover"]),
        )

        mono_font = FONTS["mono"]
        self.output.tag_configure("prefix", foreground=str(t["prompt_info"]), font=mono_font)
        self.output.tag_configure("prompt", foreground=text_primary, font=mono_font)
        self.output.tag_configure("user_input", foreground=str(t["prompt_ok"]), font=mono_font)
        self.output.tag_configure("err_header", foreground=str(t["prompt_err"]), font=mono_font)
        self.output.tag_configure("err_body", foreground=str(t["prompt_err"]), font=mono_font)
        self.output.tag_configure("sys_info", foreground=text_muted, font=mono_font)

        if self.winfo_exists():
            apply_windows_titlebar(self, self._theme)

    def clear_console(self) -> None:
        """Очищает вывод в окне DCL, сохраняя текущую строку активного ввода при необходимости."""
        pending_text = ""
        if self._waiting_input:
            try:
                pending_text = self.output.get(self._input_start_mark, "end-1c")
            except tk.TclError:
                pending_text = ""

        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        if self._waiting_input:
            self.output.mark_set(self._input_start_mark, "end-1c")
            self.output.mark_gravity(self._input_start_mark, "left")
            if pending_text:
                self.output.insert("end", pending_text, "user_input")
            self.output.mark_set("insert", "end")
        else:
            self.output.configure(state="disabled")

    def _append_output(self, text: str, tag: str | None = None) -> None:
        if not self.winfo_exists():
            return
        was_disabled = str(self.output.cget("state")) == "disabled"
        if was_disabled:
            self.output.configure(state="normal")

        lines = text.splitlines(keepends=True)
        if not lines:
            lines = [text]

        for chunk in lines:
            if chunk.startswith(">> "):
                self.output.insert("end", ">> ", "prefix")
                rest = chunk[3:]
                if rest:
                    self.output.insert("end", rest, tag)
            else:
                self.output.insert("end", chunk, tag)

        self.output.see("end")
        if was_disabled and not self._waiting_input:
            self.output.configure(state="disabled")

    def _begin_input(self, prompt_text: str) -> None:
        if not self.winfo_exists():
            self._input_queue.put(None)
            return
        self._waiting_input = True
        self.output.configure(state="normal")
        if prompt_text:
            if prompt_text.startswith(">> "):
                self.output.insert("end", ">> ", "prefix")
                self.output.insert("end", prompt_text[3:], "prompt")
            else:
                self.output.insert("end", ">> ", "prefix")
                self.output.insert("end", prompt_text, "prompt")
        else:
            self.output.insert("end", ">> ", "prefix")

        self.output.mark_set(self._input_start_mark, "end-1c")
        self.output.mark_gravity(self._input_start_mark, "left")
        self.output.mark_set("insert", "end")
        self.output.see("end")
        self.output.focus_set()

    def _on_key_press(self, event: tk.Event):
        if not self._waiting_input:
            if event.keysym in ("Up", "Down", "Left", "Right", "Prior", "Next", "Home", "End"):
                return None
            return "break"

        if event.state & 0x4:
            return None

        try:
            if self.output.compare("insert", "<", self._input_start_mark):
                self.output.mark_set("insert", "end")
        except tk.TclError:
            pass
        return None

    def _on_backspace_key(self, _event: tk.Event):
        if not self._waiting_input:
            return "break"
        try:
            if self.output.tag_ranges("sel"):
                if self.output.compare("sel.first", "<", self._input_start_mark):
                    self.output.tag_remove("sel", "1.0", self._input_start_mark)
                return None
            if self.output.compare("insert", "<=", self._input_start_mark):
                return "break"
        except tk.TclError:
            return "break"
        return None

    def _on_return_key(self, _event: tk.Event):
        if not self._waiting_input:
            return "break"
        try:
            user_val = self.output.get(self._input_start_mark, "end-1c")
        except tk.TclError:
            user_val = ""

        self.output.tag_add("user_input", self._input_start_mark, "end-1c")
        self.output.insert("end", "\n")
        self.output.configure(state="disabled")
        self._waiting_input = False
        self._input_queue.put(user_val)
        return "break"

    def _on_ctrl_c(self, _event: tk.Event):
        if self.output.tag_ranges("sel"):
            return None
        if self._running:
            self.stop_simulation()
            return "break"
        return None

    def _request_input_from_worker(self, prompt_text: str) -> str:
        if self._stop_event.is_set():
            raise EOFError("Simulation stopped")
        self.after(0, lambda: self._begin_input(prompt_text))
        val = self._input_queue.get()
        if val is None or self._stop_event.is_set():
            raise EOFError("Simulation stopped")
        return val

    def _write_from_worker(self, text: str) -> None:
        self.after(0, lambda: self._append_output(text))

    def _start_simulation(self) -> None:
        self._running = True
        self._stop_event.clear()

        def worker() -> None:
            sim_stop_cls: type[BaseException] = EOFError
            sim_err_cls: type[BaseException] = Exception
            try:
                sim_mod = load_dsl_simulator(self._gen_module)
                sim_cls = getattr(sim_mod, "DSLSimulator", None)
                sim_err_cls = getattr(sim_mod, "SimulationError", Exception)
                sim_stop_cls = getattr(sim_mod, "SimulationStopped", EOFError)

                if sim_cls is not None:
                    simulator = sim_cls(
                        lang=self._ui_lang,
                        output_fn=self._write_from_worker,
                        input_fn=self._request_input_from_worker,
                        stop_event=self._stop_event,
                    )
                    simulator.run(self._source_code)
                else:
                    simulate_fn = getattr(sim_mod, "simulate_dsl")
                    simulate_fn(
                        self._source_code,
                        lang=self._ui_lang,
                        output_fn=self._write_from_worker,
                        input_fn=self._request_input_from_worker,
                        stop_event=self._stop_event,
                    )

                self.after(0, self._on_sim_success)
            except sim_stop_cls:
                self.after(0, self._on_sim_stopped)
            except sim_err_cls as exc:
                err_text = str(exc)
                err_line = getattr(exc, "line", None) or getattr(exc, "lineno", None)
                self.after(0, lambda: self._on_sim_error(err_text, err_line, is_idle_traceback=True))

        threading.Thread(target=worker, daemon=True).start()

    def _on_sim_success(self) -> None:
        self._running = False
        self._waiting_input = False
        is_ru = self._ui_lang == "ru"
        self.status_lbl.configure(text="DCL • Завершено (код 0)" if is_ru else "DCL • Finished (code 0)")
        self._append_output(
            "\n[Процесс завершён]\n" if is_ru else "\n[Process finished]\n",
            tag="sys_info",
        )

    def _on_sim_stopped(self) -> None:
        self._running = False
        self._waiting_input = False
        is_ru = self._ui_lang == "ru"
        self.status_lbl.configure(text="DCL • Остановлено" if is_ru else "DCL • Stopped")
        self._append_output(
            "\n[Выполнение прервано пользователем]\n" if is_ru else "\n[Execution interrupted by user]\n",
            tag="err_header",
        )

    def _on_sim_error(self, err_msg: str, line_no: int | None, is_idle_traceback: bool = True) -> None:
        self._running = False
        self._waiting_input = False
        is_ru = self._ui_lang == "ru"
        self.status_lbl.configure(text="DCL • Ошибка выполнения" if is_ru else "DCL • Runtime Error")

        if self._on_error_line is not None and line_no is not None:
            try:
                self._on_error_line(line_no)
            except Exception:
                pass

        if is_idle_traceback:
            loc_str = f"line {line_no}" if line_no is not None else "module"
            tb_block = (
                f"\nTraceback (most recent call last):\n"
                f"  File \"<sclt-dsl>\", {loc_str}, in <module>\n"
                f"{err_msg}\n"
            )
            self._append_output(tb_block, tag="err_body")
        else:
            self._append_output(f"\n{err_msg}\n", tag="err_body")

    def stop_simulation(self) -> None:
        if not self._running:
            return
        self._stop_event.set()
        self._waiting_input = False
        self._input_queue.put(None)

    def _on_close(self) -> None:
        self.stop_simulation()
        try:
            self.destroy()
        except tk.TclError:
            pass