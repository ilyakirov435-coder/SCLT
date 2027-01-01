from __future__ import annotations

import ctypes
import importlib
from pathlib import Path
import re
import subprocess
import sys
import threading
import tkinter as tk

import core
from .windows.editor import pick_mono_font


# ТЕМАТИЧЕСКИЕ ПАЛИТРЫ ЦВЕТОВ И ПАРАМЕТРЫ ИЗ CORE.APP_CONFIG

APP_THEMES: dict[str, dict[str, str | int]] = core.APP_CONFIG["themes"]
APP_LANG: str = core.APP_CONFIG["LANG"]
APP_THEME: str = core.APP_CONFIG["THEME"]
CPP_MODE: str = core.DEFAULT_GEN_MODULE


# ШРИФТЫ ПРИЛОЖЕНИЯ (С ОТЛОЖЕННОЙ ИНИЦИАЛИЗАЦИЕЙ MONO ПОСЛЕ tk.Tk())

UI_FONT_FAMILY: str = core.APP_CONFIG["UI_FONT_FAMILY"]
UI_FONT_SIZE: int = core.APP_CONFIG["UI_FONT_SIZE"]
UI_SMALL_FONT_SIZE: int = core.APP_CONFIG["UI_SMALL_FONT_SIZE"]
MONO_FONT_SIZE: int = core.APP_CONFIG["MONO_FONT_SIZE"]


class _LazyFonts(dict):
    """Словарь шрифтов: 'mono' вычисляется при первом обращении после создания tk.Tk()."""

    def __getitem__(self, key: str):
        if key == "mono" and super().get("mono") is None:
            size = int(core.APP_CONFIG.get("MONO_FONT_SIZE", MONO_FONT_SIZE))
            try:
                mono = pick_mono_font(size)
                if tk._default_root is not None:
                    super().__setitem__("mono", mono)
                return mono
            except RuntimeError:
                return ("Courier New", size)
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


def reload_config(config_path: Path | None = None) -> None:
    """Перечитывает корневой конфиг через core и обновляет шрифты, палитры, тему и язык UI."""
    global APP_LANG, APP_THEME, CPP_MODE, UI_FONT_FAMILY, UI_FONT_SIZE, UI_SMALL_FONT_SIZE, MONO_FONT_SIZE
    cfg = core.reload_app_config(config_path)

    APP_LANG = cfg["LANG"]
    APP_THEME = cfg["THEME"]
    CPP_MODE = core.DEFAULT_GEN_MODULE
    UI_FONT_FAMILY = cfg["UI_FONT_FAMILY"]
    UI_FONT_SIZE = cfg["UI_FONT_SIZE"]
    UI_SMALL_FONT_SIZE = cfg["UI_SMALL_FONT_SIZE"]
    MONO_FONT_SIZE = cfg["MONO_FONT_SIZE"]

    FONTS["ui"] = (UI_FONT_FAMILY, UI_FONT_SIZE)
    FONTS["ui_bold"] = (UI_FONT_FAMILY, UI_FONT_SIZE, "bold")
    FONTS["ui_small"] = (UI_FONT_FAMILY, UI_SMALL_FONT_SIZE)
    FONTS["ui_small_bold"] = (UI_FONT_FAMILY, UI_SMALL_FONT_SIZE, "bold")
    FONTS["mono"] = None


def invalidate_mono_font() -> None:
    """Сбрасывает кэш FONTS['mono'] после Ctrl+/- (размер уже в core.APP_CONFIG)."""
    try:
        FONTS["mono"] = None
    except Exception:
        pass


# ГОРЯЧИЕ КЛАВИШИ (EN / RU)

SAVE_KEYS = {"s", "ы"}
NEW_KEYS = {"n", "т"}
RUN_KEYS = {"r", "к"}
SIDEBAR_KEYS = {"b", "и"}


# БАЗОВЫЕ УТИЛИТЫ ОКНА И СИСТЕМЫ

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
            for rel in ("icons/icon.ico", "icon.ico"):
                ico = base / rel
                if ico.exists():
                    win.iconbitmap(default=str(ico))
                    return
    except Exception:
        pass


def center_window(win: tk.Misc, width: int | None = None, height: int | None = None) -> None:
    """Центрирует окно по родителю (для Toplevel) или по экрану (для главного окна)."""
    win.update_idletasks()
    w = width or win.winfo_width() or win.winfo_reqwidth()
    h = height or win.winfo_height() or win.winfo_reqheight()

    parent = getattr(win, "master", None)
    if isinstance(win, tk.Toplevel) and parent is not None and parent.winfo_exists():
        parent.update_idletasks()
        pw = parent.winfo_width()
        ph = parent.winfo_height()
        if pw > 1 and ph > 1:
            x = max(0, parent.winfo_rootx() + (pw - w) // 2)
            y = max(0, parent.winfo_rooty() + (ph - h) // 2)
            win.geometry(f"{w}x{h}+{x}+{y}")
            return

    sw = win.winfo_screenwidth()
    sh = win.winfo_screenheight()
    x = max(0, (sw - w) // 2)
    y = max(0, (sh - h) // 2)
    win.geometry(f"{w}x{h}+{x}+{y}")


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

        t = APP_THEMES[theme]
        caption_color = ctypes.c_uint(int(t["titlebar_color"]))
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(35),
            ctypes.byref(caption_color),
            ctypes.sizeof(caption_color),
        )

        border_color = ctypes.c_uint(int(t["border_color"]))
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(34),
            ctypes.byref(border_color),
            ctypes.sizeof(border_color),
        )

        text_color = ctypes.c_uint(int(t["titlebar_text"]))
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


# ОБЩИЕ ХЕЛПЕРЫ ПАКЕТОВ, ПОДСВЕТКИ И ВНЕШНИХ КОМПИЛЯТОРОВ

def extract_error_line(err_msg: str) -> int | None:
    m = re.search(r"(?:[Сс]трок[ае]|[Ll]ine)\s+(\d+)", err_msg)
    if m:
        return int(m.group(1))
    return None


def clean_pkg_name(gen_module: str) -> str:
    pkg = gen_module.strip()
    if pkg.endswith(".py"):
        pkg = pkg[:-3]
    return pkg or core.DEFAULT_GEN_MODULE


def get_compilers_config_path() -> Path:
    app_ide_cmp = core.get_app_dir() / "ide" / "compilers.txt"
    if app_ide_cmp.exists():
        return app_ide_cmp
    local_cmp = Path(__file__).resolve().parent / "compilers.txt"
    if local_cmp.exists() and not getattr(sys, "frozen", False):
        return local_cmp
    return app_ide_cmp


def load_compilers_config() -> dict[str, str]:
    """Читает привязки компиляторов формата: genCpp = C:/MinGW/bin/g++.exe"""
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
                    pkg = clean_pkg_name(pkg)
                    exe_path = exe_path.strip().strip('"')
                    if pkg and exe_path:
                        compilers[pkg] = exe_path
                return compilers
            except OSError:
                pass
    return compilers


def save_compilers_config(compilers: dict[str, str]) -> Path:
    cfg_path = get_compilers_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"{clean_pkg_name(k)} = {v.strip()}" for k, v in compilers.items() if k.strip() and v.strip()]
    cfg_path.write_text(("\n".join(lines) + "\n") if lines else "", encoding="utf-8")
    return cfg_path


def derive_lang_alias(pkg_name: str) -> str:
    clean = clean_pkg_name(pkg_name)
    if clean.lower().startswith("gen") and len(clean) > 3:
        clean = clean[3:]
    alias = re.sub(r"[^A-Za-z0-9_+-]+", "", clean).lower()
    return alias or pkg_name.lower()


def discover_installed_packages() -> dict[str, str]:
    """Возвращает {alias: pkg_name} на основе core.LANG_PACKAGES и папок внутри langs/."""
    langs = dict(core.LANG_PACKAGES)
    known_pkgs = {clean_pkg_name(v): k for k, v in langs.items()}

    for base in (core.get_app_dir(), Path(__file__).resolve().parent.parent, core.get_bundle_dir()):
        langs_dir = base / "langs"
        if not langs_dir.is_dir():
            continue
        for entry in sorted(langs_dir.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_dir() or entry.name.startswith((".", "__")):
                continue
            pkg = entry.name
            if pkg not in known_pkgs:
                meta_name, _ = core.get_lang_meta(pkg)
                alias = meta_name if meta_name != pkg else derive_lang_alias(pkg)
                if alias in langs and clean_pkg_name(langs[alias]) != pkg:
                    alias = pkg.lower()
                langs[alias] = pkg
                known_pkgs[pkg] = alias
    return langs


def get_pkg_file_ext(gen_module: str) -> str:
    _, ext = core.get_lang_meta(gen_module)
    return ext or core.TARGET_EXT


def load_lang_subpackage(gen_module: str, role: str):
    ensure_runtime_sys_path()
    pkg = clean_pkg_name(gen_module)
    candidates = [f"langs.{pkg}.lang.{role}", f"langs.{pkg}.{role}", f"langs.{pkg}"]
    if role == "parser":
        candidates.insert(0, f"langs.{pkg}.lang.main_parser")
    elif role == "inspector":
        candidates.insert(0, f"langs.{pkg}.main_inspector")
    for mod_path in candidates:
        try:
            return importlib.import_module(mod_path)
        except ImportError:
            continue
    raise ImportError(f"Module '{role}' not found in package 'langs.{pkg}'.")


def load_dsl_simulator(gen_module: str | None = None):
    """Загружает модуль симуляции DSL (main_sim / simulation) для выбранного пакета языка."""
    ensure_runtime_sys_path()
    pkg = clean_pkg_name(gen_module or core.DEFAULT_GEN_MODULE)
    candidates = (
        f"langs.{pkg}.lang.parser.main_sim",
        f"langs.{pkg}.lang.parser.simulation",
        f"langs.{pkg}.lang.main_parser",
        f"langs.{pkg}.lang.parser",
        "langs.genCpp.lang.parser.main_sim",
        "langs.genCpp.lang.parser.simulation",
        "langs.genCpp.lang.main_parser",
    )
    import_errors: list[str] = []
    for mod_path in candidates:
        try:
            mod = importlib.import_module(mod_path)
            if hasattr(mod, "DSLSimulator") or hasattr(mod, "simulate_dsl"):
                return mod
        except ModuleNotFoundError as exc:
            if exc.name != mod_path:
                import_errors.append(f"{mod_path}: {exc}")
        except ImportError as exc:
            import_errors.append(f"{mod_path}: {exc}")

    detail = f" ({'; '.join(import_errors)})" if import_errors else ""
    raise ImportError(f"DSL simulation module not found in 'langs.{pkg}'{detail}")


def create_syntax_highlighter(gen_module: str, text_widget: tk.Text, theme: str):
    """Создаёт подсветку синтаксиса для выбранного пакета языка.

    Ищет класс SyntaxHighlighter в langs.<pkg>.lang.highlighter, langs.<pkg>.highlighter,
    langs.<pkg> и ide.highlighter. НЕ глотает ImportError внутри найденного модуля —
    пробрасывает его наверх, чтобы реальная причина сбоя была видна в traceback.
    """
    ensure_runtime_sys_path()
    pkg = clean_pkg_name(gen_module)

    candidates = (
        f"langs.{pkg}.lang.highlighter",
        f"langs.{pkg}.highlighter",
        f"langs.{pkg}",
        "ide.highlighter",
    )

    for mod_path in candidates:
        try:
            mod = importlib.import_module(mod_path)
        except ModuleNotFoundError as exc:
            # "Модуль не найден" для самого кандидата — норма, пробуем следующий.
            # А вот если не найден какой-то ВНУТРЕННИЙ модуль (exc.name != mod_path
            # и не подмодуль mod_path) — это реальная поломка, пробрасываем.
            if exc.name == mod_path or (exc.name or "").startswith(mod_path + "."):
                continue
            raise
        except ImportError:
            # Импорт самого модуля упал (например, NameError/ImportError внутри) —
            # не глотаем, показываем traceback.
            raise

        cls = getattr(mod, "SyntaxHighlighter", None)
        if cls is not None:
            return cls(text_widget, theme=theme)

    raise ImportError(f"SyntaxHighlighter not found in 'langs.{pkg}'.")


def get_prompt_text(gen_module: str, ui_lang: str, kind: str) -> str:
    ensure_runtime_sys_path()
    pkg = clean_pkg_name(gen_module)
    list_name = "COMPILE_PROMPTS" if kind == "comp" else "DECOMPILE_PROMPTS"
    idx = 1 if ui_lang == "ru" else 0
    for mod_path in (f"langs.{pkg}.lang.prompts", f"langs.{pkg}.prompts", f"langs.{pkg}"):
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


def run_external_compiler(
    widget: tk.Misc,
    compiler_path: Path,
    src_path: Path,
    on_done,
) -> None:
    """Асинхронно компилирует и запускает файл через внешний компилятор/интерпретатор."""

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
            widget.after(0, lambda: on_done(False, str(exc)))
            return

        if proc.returncode != 0:
            err_out = (proc.stderr or proc.stdout or f"Exit code {proc.returncode}").strip()
            widget.after(0, lambda: on_done(False, err_out))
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
                widget.after(0, lambda: on_done(run_proc.returncode == 0, combined))
            except Exception as exc:
                widget.after(0, lambda: on_done(False, f"Run error: {exc}"))
        else:
            out_txt = (proc.stdout or proc.stderr or "Done (exit code 0)").strip()
            widget.after(0, lambda: on_done(True, out_txt))

    threading.Thread(target=worker, daemon=True).start()


# ОБЩИЕ UI-ВИДЖЕТЫ (КНОПКИ И ВСПЛЫВАЮЩИЕ МЕНЮ)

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
        active_theme = core.APP_CONFIG.get("THEME", "light")
        t = APP_THEMES.get(active_theme) or APP_THEMES["light"]
        self._bg = str(t["toolbar_bg"])
        self._fg = str(t["text_muted"])
        self._hover_fg = str(t["text_primary"])
        self._hover_bg = str(t["btn_hover"])
        self._active_bg = str(t["btn_active"])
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
        theme: str | None = None,
        font=FONTS["ui"],
        min_width: int = 120,
    ) -> None:
        super().__init__(master)
        self.overrideredirect(True)
        self.transient(master.winfo_toplevel())
        resolved_theme = theme or core.APP_CONFIG.get("THEME", "light")
        t = APP_THEMES[resolved_theme]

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


# СВЯЗУЮЩИЕ ССЫЛКИ НА МОДУЛИ РЕДАКТОРА, НАСТРОЕК, АНАЛИЗА И СИМУЛЯЦИИ

from .windows.analysis import AnalysisWindow  # noqa: E402
from .windows.dcl import DCLWindow  # noqa: E402
from .windows.dsl_test import is_valid_dsl_code, validate_dsl_before_sim  # noqa: E402
from .windows.main_window import SCLTApp  # noqa: E402
from .windows.settings import SettingsWindow  # noqa: E402

__all__ = [
    "APP_THEMES",
    "APP_LANG",
    "APP_THEME",
    "CPP_MODE",
    "FONTS",
    "UI_FONT_FAMILY",
    "UI_FONT_SIZE",
    "UI_SMALL_FONT_SIZE",
    "MONO_FONT_SIZE",
    "reload_config",
    "invalidate_mono_font",
    "SAVE_KEYS",
    "NEW_KEYS",
    "RUN_KEYS",
    "SIDEBAR_KEYS",
    "ensure_runtime_sys_path",
    "setup_dpi_awareness",
    "apply_window_icon",
    "center_window",
    "center_over_parent",
    "apply_windows_titlebar",
    "extract_error_line",
    "clean_pkg_name",
    "get_compilers_config_path",
    "load_compilers_config",
    "save_compilers_config",
    "derive_lang_alias",
    "discover_installed_packages",
    "get_pkg_file_ext",
    "load_lang_subpackage",
    "load_dsl_simulator",
    "create_syntax_highlighter",
    "get_prompt_text",
    "run_external_compiler",
    "MinimalButton",
    "BorderlessPopup",
    "AnalysisWindow",
    "DCLWindow",
    "is_valid_dsl_code",
    "validate_dsl_before_sim",
    "SettingsWindow",
    "SCLTApp",
]