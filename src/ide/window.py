from __future__ import annotations

import ctypes
import importlib
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog
import zipfile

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
RUN_KEYS = {"r", "к"}


def _ensure_runtime_sys_path() -> None:
    app_dir_str = str(core.get_app_dir())
    if app_dir_str not in sys.path:
        sys.path.insert(0, app_dir_str)


_ensure_runtime_sys_path()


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
        for base in (core.get_app_dir(), core.get_bundle_dir()):
            ico = base / "icon.ico"
            if ico.exists():
                win.iconbitmap(default=str(ico))
                return
    except Exception:
        pass


def _center_over_parent(win: tk.Toplevel, parent: tk.Misc, width: int, height: int) -> None:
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
            ctypes.c_uint(35),
            ctypes.byref(caption_color),
            ctypes.sizeof(caption_color),
        )

        border_color = ctypes.c_uint(APP_THEMES[theme]["border_color"])
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(34),
            ctypes.byref(border_color),
            ctypes.sizeof(border_color),
        )

        text_color = ctypes.c_uint(APP_THEMES[theme]["titlebar_text"])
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


def _get_compilers_config_path() -> Path:
    app_ide_cmp = core.get_app_dir() / "ide" / "compilers.txt"
    if app_ide_cmp.exists():
        return app_ide_cmp
    local_cmp = Path(__file__).resolve().parent / "compilers.txt"
    if local_cmp.exists() and not getattr(sys, "frozen", False):
        return local_cmp
    return app_ide_cmp


def _load_compilers_config() -> dict[str, str]:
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
                    pkg = _clean_pkg_name(pkg)
                    exe_path = exe_path.strip().strip('"')
                    if pkg and exe_path:
                        compilers[pkg] = exe_path
                return compilers
            except OSError:
                pass
    return compilers


def _save_compilers_config(compilers: dict[str, str]) -> Path:
    cfg_path = _get_compilers_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"{_clean_pkg_name(k)} = {v.strip()}" for k, v in compilers.items() if k.strip() and v.strip()]
    cfg_path.write_text(("\n".join(lines) + "\n") if lines else "", encoding="utf-8")
    return cfg_path


def _discover_installed_packages() -> dict[str, str]:
    """Возвращает {alias: pkg_name} на основе config.txt и папок внутри langs/."""
    langs, _ = _load_ide_config()
    known_pkgs = {_clean_pkg_name(v): k for k, v in langs.items()}

    for base in (core.get_app_dir(), Path(__file__).resolve().parent.parent, core.get_bundle_dir()):
        langs_dir = base / "langs"
        if not langs_dir.is_dir():
            continue
        for entry in sorted(langs_dir.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_dir() or entry.name.startswith((".", "__")):
                continue
            pkg = entry.name
            if pkg not in known_pkgs:
                meta_name, _ = _read_pkg_config(entry)
                alias = meta_name or _derive_lang_alias(pkg)
                if alias in langs and _clean_pkg_name(langs[alias]) != pkg:
                    alias = pkg.lower()
                langs[alias] = pkg
                known_pkgs[pkg] = alias
    return langs


def _read_pkg_config(pkg_dir: Path) -> tuple[str | None, str | None]:
    """Читает name: ...; и file: ...; из langs/<pkg>/config (или config.txt)."""
    for fname in ("config", "config.txt", "manifest.txt"):
        cfg = pkg_dir / fname
        if not cfg.is_file():
            continue
        try:
            raw = cfg.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        p_name: str | None = None
        p_ext: str | None = None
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
            if k == "name" and v:
                p_name = v
            elif k in ("file", "ext", "extension") and v:
                p_ext = v if v.startswith(".") else f".{v}"
        if p_name or p_ext:
            return p_name, p_ext
    return None, None


def _get_pkg_file_ext(gen_module: str) -> str:
    if hasattr(core, "get_lang_meta"):
        _, ext = core.get_lang_meta(gen_module)
        if ext:
            return ext
    pkg = _clean_pkg_name(gen_module)
    for base in (core.get_app_dir(), Path(__file__).resolve().parent.parent, core.get_bundle_dir()):
        _, ext = _read_pkg_config(base / "langs" / pkg)
        if ext:
            return ext
    return ".cpp"


def _load_ide_config() -> tuple[dict[str, str], str]:
    langs: dict[str, str] = {}
    ui_lang = "eng"
    candidates = [
        core.get_app_dir() / "ide" / "config.txt",
        core.get_app_dir() / "config.txt",
        Path(__file__).resolve().parent / "config.txt",
        core.get_bundle_dir() / "ide" / "config.txt",
        core.get_bundle_dir() / "config.txt",
    ]
    for cfg_path in candidates:
        if cfg_path.is_file():
            try:
                parsed_langs: dict[str, str] = {}
                parsed_ui = ui_lang
                for raw in cfg_path.read_text(encoding="utf-8").splitlines():
                    line = raw.strip()
                    if not line or line.startswith(("#", "//")):
                        continue
                    if line.upper().startswith("LANG:"):
                        val = line.split(":", 1)[1].strip().lower()
                        parsed_ui = "ru" if val in ("ru", "rus", "russian") else "eng"
                        continue
                    if "=" in line:
                        lang_name, gen_name = line.split("=", 1)
                        lang_name = lang_name.strip()
                        gen_name = gen_name.strip()
                        if lang_name and gen_name:
                            parsed_langs[lang_name] = gen_name
                if parsed_langs:
                    return parsed_langs, parsed_ui
            except OSError:
                pass
    return {"cpp": "genCpp"}, ui_lang


def _save_ide_config(langs: dict[str, str], ui_lang: str) -> Path:
    cfg_path = _get_writable_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    clean_ui = "ru" if ui_lang == "ru" else "eng"
    lines = [f"{k} = {v}" for k, v in langs.items() if k.strip() and v.strip()]
    if not lines:
        lines = ["cpp = genCpp"]
    lines.append(f"LANG: {clean_ui}")
    cfg_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return cfg_path


def _derive_lang_alias(pkg_name: str) -> str:
    clean = _clean_pkg_name(pkg_name)
    if clean.lower().startswith("gen") and len(clean) > 3:
        clean = clean[3:]
    alias = re.sub(r"[^A-Za-z0-9_+-]+", "", clean).lower()
    return alias or pkg_name.lower()


def _install_gen_from_zip(zip_path: Path, parent_win: tk.Misc, ui_lang: str = "eng") -> tuple[str, str]:
    _ensure_runtime_sys_path()
    if not zipfile.is_zipfile(zip_path):
        raise ValueError(
            "Выбранный файл не является корректным ZIP-архивом."
            if ui_lang == "ru"
            else "Selected file is not a valid ZIP archive."
        )

    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = [info for info in zf.infolist() if not info.filename.startswith("__MACOSX/")]
        file_entries = [info for info in infos if not info.is_dir()]
        if not file_entries:
            raise ValueError("ZIP-архив пуст." if ui_lang == "ru" else "ZIP archive is empty.")

        top_segments: set[str] = set()
        has_root_files = False
        for info in file_entries:
            pure = Path(info.filename)
            if pure.is_absolute() or ".." in pure.parts:
                raise ValueError(
                    f"Небезопасный путь внутри архива: {info.filename}"
                    if ui_lang == "ru"
                    else f"Unsafe path inside archive: {info.filename}"
                )
            if len(pure.parts) == 1:
                has_root_files = True
            else:
                top_segments.add(pure.parts[0])

        strip_top_dir = False
        if not has_root_files and len(top_segments) == 1:
            raw_pkg = next(iter(top_segments))
            strip_top_dir = True
        else:
            raw_pkg = zip_path.stem

        pkg_name = re.sub(r"[^A-Za-z0-9_]+", "_", raw_pkg).strip("_")
        if not pkg_name or pkg_name[0].isdigit():
            pkg_name = f"gen_{pkg_name}" if pkg_name else "genCustom"

        py_files: list[str] = []
        embedded_alias: str | None = None
        for info in file_entries:
            parts = Path(info.filename).parts
            rel_parts = parts[1:] if strip_top_dir else parts
            if not rel_parts:
                continue
            rel_name = "/".join(rel_parts)
            if rel_name.endswith(".py"):
                py_files.append(rel_name)
            if len(rel_parts) == 1 and rel_parts[0].lower() in ("config", "config.txt", "manifest.txt"):
                try:
                    raw_meta = zf.read(info.filename).decode("utf-8", errors="ignore")
                    for line in raw_meta.splitlines():
                        s = line.strip()
                        if not s or s.startswith(("#", "//")):
                            continue
                        if s.endswith(";"):
                            s = s[:-1].strip()
                        if ":" in s:
                            k, v = s.split(":", 1)
                            if k.strip().lower() == "name" and v.strip():
                                embedded_alias = v.strip().strip('"').strip("'")
                                break
                        elif "=" in s:
                            k, v = s.split("=", 1)
                            if _clean_pkg_name(v) == pkg_name and k.strip():
                                embedded_alias = k.strip()
                                break
                except Exception:
                    pass

        if not py_files:
            raise ValueError(
                "В архиве не найдены Python-модули генератора (.py)."
                if ui_lang == "ru"
                else "No generator Python modules (.py) found in the archive."
            )

        langs_root = core.get_app_dir() / "langs"
        target_pkg_dir = langs_root / pkg_name

        if target_pkg_dir.exists():
            ask_msg = (
                f"Генератор '{pkg_name}' уже установлен. Перезаписать?"
                if ui_lang == "ru"
                else f"Generator '{pkg_name}' is already installed. Overwrite?"
            )
            if not messagebox.askyesno("SCLT", ask_msg, parent=parent_win):
                raise RuntimeError(
                    "Импорт отменён пользователем."
                    if ui_lang == "ru"
                    else "Import cancelled by user."
                )
            shutil.rmtree(target_pkg_dir, ignore_errors=True)

        langs_root.mkdir(parents=True, exist_ok=True)
        langs_init = langs_root / "__init__.py"
        if not langs_init.exists():
            langs_init.write_text("", encoding="utf-8")

        target_pkg_dir.mkdir(parents=True, exist_ok=True)

        for info in file_entries:
            parts = Path(info.filename).parts
            rel_parts = parts[1:] if strip_top_dir else parts
            if not rel_parts:
                continue
            dest_file = target_pkg_dir.joinpath(*rel_parts)
            dest_file.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src_f, open(dest_file, "wb") as dst_f:
                shutil.copyfileobj(src_f, dst_f)

        pkg_init = target_pkg_dir / "__init__.py"
        if not pkg_init.exists():
            pkg_init.write_text("", encoding="utf-8")
        lang_sub = target_pkg_dir / "lang"
        if lang_sub.is_dir() and not (lang_sub / "__init__.py").exists():
            (lang_sub / "__init__.py").write_text("", encoding="utf-8")

    alias = embedded_alias or _derive_lang_alias(pkg_name)
    cur_langs, cur_ui = _load_ide_config()

    existing_for_pkg = next((k for k, v in cur_langs.items() if _clean_pkg_name(v) == pkg_name), None)
    if existing_for_pkg:
        alias = existing_for_pkg
    else:
        cur_langs[alias] = pkg_name

    _save_ide_config(cur_langs, cur_ui)
    importlib.invalidate_caches()
    return alias, pkg_name


def _load_lang_subpackage(gen_module: str, role: str):
    _ensure_runtime_sys_path()
    pkg = _clean_pkg_name(gen_module)
    for mod_path in (f"langs.{pkg}.lang.{role}", f"langs.{pkg}.{role}", f"langs.{pkg}"):
        try:
            return importlib.import_module(mod_path)
        except ImportError:
            continue
    raise ImportError(f"Module '{role}' not found in package 'langs.{pkg}'.")


def _create_syntax_highlighter(gen_module: str, text_widget: tk.Text, theme: str):
    _ensure_runtime_sys_path()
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


def _get_prompt_text(gen_module: str, ui_lang: str, kind: str) -> str:
    _ensure_runtime_sys_path()
    pkg = _clean_pkg_name(gen_module)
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


class MinimalButton(tk.Label):
    def __init__(self, master, text: str, command, font=("Segoe UI", 9), anchor="center", padx=8, pady=4) -> None:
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
        font=("Segoe UI", 9),
        min_width: int = 120,
    ) -> None:
        super().__init__(master)
        self.overrideredirect(True)
        self.transient(master.winfo_toplevel())
        t = APP_THEMES[theme]

        self.configure(bg=t["border"], bd=0, highlightthickness=0)
        container = tk.Frame(self, bg=t["sidebar_bg"], bd=0, highlightthickness=0)
        container.pack(fill="both", expand=True, padx=1, pady=1)

        for label, cmd in items:
            if label is None:
                sep = tk.Frame(container, height=1, bg=t["border"], bd=0, highlightthickness=0)
                sep.pack(fill="x", padx=6, pady=3)
                continue

            enabled = cmd is not None
            fg_col = t["text_primary"] if enabled else t["text_muted"]
            row = tk.Label(
                container,
                text=label,
                bg=t["sidebar_bg"],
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
                    lambda _e, r=row: r.configure(bg=t["list_select_bg"], fg=t["list_select_fg"]),
                )
                row.bind(
                    "<Leave>",
                    lambda _e, r=row: r.configure(bg=t["sidebar_bg"], fg=t["text_primary"]),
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


class SettingsWindow(tk.Toplevel):
    """Окно настроек по центру главного окна без белых рамок: язык, пакеты, компиляторы."""

    def __init__(
        self,
        master: tk.Tk,
        app: "SCLTApp",
        theme: str = "light",
        ui_lang: str = "eng",
    ) -> None:
        super().__init__(master)
        self._app = app
        self._theme = theme
        self._ui_lang = ui_lang
        self._active_popup: BorderlessPopup | None = None
        self._pkg_buttons: list[MinimalButton] = []

        self.title("SCLT — Settings" if ui_lang != "ru" else "SCLT — Настройки")
        self.resizable(False, False)
        self.transient(master)
        _apply_window_icon(self)
        _center_over_parent(self, master, 520, 410)

        ui_font = ("Segoe UI", 9)
        bold_font = ("Segoe UI", 9, "bold")

        self.container = tk.Frame(self, bd=0, highlightthickness=0)
        self.container.pack(fill="both", expand=True, padx=20, pady=16)

        # 1. Язык интерфейса
        self.row_lang = tk.Frame(self.container, bd=0, highlightthickness=0)
        self.row_lang.pack(fill="x", pady=(2, 10))

        self.lbl_lang = tk.Label(self.row_lang, font=ui_font, anchor="w")
        self.lbl_lang.pack(side="left")

        self.lang_box = tk.Frame(self.row_lang, bd=0, highlightthickness=0)
        self.lang_box.pack(side="right")

        self.lang_select_btn = MinimalButton(
            self.lang_box,
            text=self._format_lang_label(self._ui_lang),
            command=self._open_lang_popup,
            font=bold_font,
            padx=12,
            pady=4,
        )
        self.lang_select_btn.pack(padx=1, pady=1)

        # 2. Загрузка нового пакета из .zip
        self.row_gen = tk.Frame(self.container, bd=0, highlightthickness=0)
        self.row_gen.pack(fill="x", pady=(0, 12))

        self.lbl_gen = tk.Label(self.row_gen, font=ui_font, anchor="w")
        self.lbl_gen.pack(side="left")

        self.gen_box = tk.Frame(self.row_gen, bd=0, highlightthickness=0)
        self.gen_box.pack(side="right")

        self.load_zip_btn = MinimalButton(
            self.gen_box,
            text="Load .zip",
            command=self._on_import_zip,
            font=bold_font,
            padx=12,
            pady=4,
        )
        self.load_zip_btn.pack(padx=1, pady=1)

        self.sep = tk.Frame(self.container, height=1, bd=0, highlightthickness=0)
        self.sep.pack(fill="x", pady=(0, 10))

        # 3. Установленные пакеты и подключение сторонних компиляторов
        self.lbl_pkgs = tk.Label(self.container, font=bold_font, anchor="w")
        self.lbl_pkgs.pack(fill="x", pady=(0, 6))

        self.pkgs_outer = tk.Frame(self.container, bd=0, highlightthickness=0)
        self.pkgs_outer.pack(fill="both", expand=True, pady=(0, 10))

        self.pkgs_canvas = tk.Canvas(self.pkgs_outer, bd=0, highlightthickness=0)
        self.pkgs_scroll = SlimScrollbar(
            self.pkgs_outer, orient="vertical", command=self.pkgs_canvas.yview, thickness=6
        )
        self.pkgs_canvas.configure(yscrollcommand=self.pkgs_scroll.set)
        self.pkgs_canvas.pack(side="left", fill="both", expand=True, padx=(1, 0), pady=1)
        self.pkgs_scroll.pack(side="right", fill="y", padx=(0, 1), pady=1)

        self.pkgs_inner = tk.Frame(self.pkgs_canvas, bd=0, highlightthickness=0)
        self._pkgs_win_id = self.pkgs_canvas.create_window((0, 0), window=self.pkgs_inner, anchor="nw")

        self.pkgs_inner.bind(
            "<Configure>",
            lambda _e: self.pkgs_canvas.configure(scrollregion=self.pkgs_canvas.bbox("all")),
        )
        self.pkgs_canvas.bind(
            "<Configure>",
            lambda e: self.pkgs_canvas.itemconfigure(self._pkgs_win_id, width=e.width),
        )

        # Статус внизу
        self.status_lbl = tk.Label(self.container, text="", font=("Segoe UI", 8), anchor="w")
        self.status_lbl.pack(fill="x", side="bottom")

        self._refresh_texts()
        self._rebuild_packages_list()
        self.apply_theme(theme)
        self.bind("<Escape>", lambda _e: self.destroy())
        self.after(20, lambda: _apply_windows_titlebar(self, self._theme))

    def _format_lang_label(self, code: str) -> str:
        return "ru (Русский)  ▾" if code == "ru" else "eng (English)  ▾"

    def _refresh_texts(self) -> None:
        is_ru = self._ui_lang == "ru"
        self.title("SCLT — Настройки" if is_ru else "SCLT — Settings")
        self.lbl_lang.configure(text="Язык (config.txt):" if is_ru else "Language (config.txt):")
        self.lbl_gen.configure(text="Добавить пакет (.zip):" if is_ru else "Add package (.zip):")
        self.lbl_pkgs.configure(
            text="Пакеты и сторонние компиляторы:" if is_ru else "Packages & external compilers:"
        )
        self.lang_select_btn.configure(text=self._format_lang_label(self._ui_lang))
        self.load_zip_btn.configure(text="Загрузить .zip" if is_ru else "Load .zip")

    def _rebuild_packages_list(self) -> None:
        for child in self.pkgs_inner.winfo_children():
            child.destroy()
        self._pkg_buttons.clear()

        t = APP_THEMES[self._theme]
        is_ru = self._ui_lang == "ru"
        pkgs = _discover_installed_packages()
        compilers = _load_compilers_config()

        for idx, (alias, gen_mod) in enumerate(pkgs.items()):
            pkg = _clean_pkg_name(gen_mod)
            ext = _get_pkg_file_ext(pkg)
            comp_path = compilers.get(pkg, "")

            row = tk.Frame(self.pkgs_inner, bg=t["sidebar_bg"], bd=0, highlightthickness=0)
            row.pack(fill="x", padx=8, pady=(6 if idx == 0 else 4, 4))

            info_col = tk.Frame(row, bg=t["sidebar_bg"], bd=0, highlightthickness=0)
            info_col.pack(side="left", fill="x", expand=True)

            title_lbl = tk.Label(
                info_col,
                text=f"{alias}  ({pkg} • {ext})",
                font=("Segoe UI", 9, "bold"),
                bg=t["sidebar_bg"],
                fg=t["text_primary"],
                anchor="w",
            )
            title_lbl.pack(fill="x")

            if comp_path:
                comp_display = comp_path if len(comp_path) <= 42 else f"...{comp_path[-39:]}"
                sub_fg = t["prompt_ok"]
            else:
                comp_display = "Компилятор не подключён" if is_ru else "Compiler not linked"
                sub_fg = t["text_muted"]

            sub_lbl = tk.Label(
                info_col,
                text=comp_display,
                font=("Segoe UI", 8),
                bg=t["sidebar_bg"],
                fg=sub_fg,
                anchor="w",
            )
            sub_lbl.pack(fill="x")

            if comp_path:
                clear_btn = MinimalButton(
                    row,
                    text="×",
                    command=lambda p=pkg: self._unlink_compiler(p),
                    font=("Segoe UI", 9, "bold"),
                    padx=6,
                    pady=3,
                )
                clear_btn.apply_colors(
                    t["sidebar_bg"], t["text_muted"], t["prompt_err"], t["btn_hover"], t["btn_active"]
                )
                clear_btn.pack(side="right", padx=(2, 0))
                self._pkg_buttons.append(clear_btn)

            link_text = ("Изменить" if comp_path else "Подключить") if is_ru else ("Change" if comp_path else "Link")
            link_btn = MinimalButton(
                row,
                text=link_text,
                command=lambda p=pkg, a=alias: self._link_compiler(p, a),
                font=("Segoe UI", 8, "bold"),
                padx=10,
                pady=4,
            )
            link_btn.apply_colors(
                t["toolbar_bg"], t["text_primary"], t["list_select_fg"], t["list_select_bg"], t["btn_active"]
            )
            link_btn.pack(side="right", padx=(6, 0))
            self._pkg_buttons.append(link_btn)

            if idx < len(pkgs) - 1:
                div = tk.Frame(self.pkgs_inner, height=1, bg=t["border"], bd=0, highlightthickness=0)
                div.pack(fill="x", padx=8, pady=(2, 0))

    def _link_compiler(self, pkg_name: str, alias: str) -> None:
        is_ru = self._ui_lang == "ru"
        title = (
            f"Выберите компилятор / интерпретатор для {alias} ({pkg_name})"
            if is_ru
            else f"Select compiler / runtime for {alias} ({pkg_name})"
        )
        filetypes = (
            [("Executables", "*.exe *.bat *.cmd"), ("All files", "*.*")]
            if sys.platform == "win32"
            else [("All files", "*")]
        )
        chosen = filedialog.askopenfilename(
            parent=self,
            title=title,
            initialdir=str(core.get_app_dir()),
            filetypes=filetypes,
        )
        if not chosen:
            return

        compilers = _load_compilers_config()
        compilers[pkg_name] = chosen
        try:
            _save_compilers_config(compilers)
        except OSError as exc:
            self.status_lbl.configure(
                text=f"Ошибка сохранения: {exc}" if is_ru else f"Save error: {exc}",
                fg=APP_THEMES[self._theme]["prompt_err"],
            )
            return

        self._rebuild_packages_list()
        self._app.on_settings_updated(switch_to_alias=None)
        msg = (
            f"Компилятор для {alias} подключён: {Path(chosen).name}"
            if is_ru
            else f"Compiler linked for {alias}: {Path(chosen).name}"
        )
        self.status_lbl.configure(text=msg, fg=APP_THEMES[self._theme]["prompt_ok"])

    def _unlink_compiler(self, pkg_name: str) -> None:
        is_ru = self._ui_lang == "ru"
        compilers = _load_compilers_config()
        if pkg_name in compilers:
            del compilers[pkg_name]
            _save_compilers_config(compilers)
        self._rebuild_packages_list()
        self._app.on_settings_updated(switch_to_alias=None)
        self.status_lbl.configure(
            text=f"Компилятор отключён ({pkg_name})" if is_ru else f"Compiler unlinked ({pkg_name})",
            fg=APP_THEMES[self._theme]["text_muted"],
        )

    def apply_theme(self, theme: str) -> None:
        self._theme = theme
        t = APP_THEMES[theme]
        self.configure(bg=t["surface_bg"])
        self.container.configure(bg=t["surface_bg"])
        self.row_lang.configure(bg=t["surface_bg"])
        self.row_gen.configure(bg=t["surface_bg"])
        self.lbl_lang.configure(bg=t["surface_bg"], fg=t["text_primary"])
        self.lbl_gen.configure(bg=t["surface_bg"], fg=t["text_primary"])
        self.lbl_pkgs.configure(bg=t["surface_bg"], fg=t["text_primary"])
        self.sep.configure(bg=t["border"])
        self.status_lbl.configure(bg=t["surface_bg"], fg=t["text_muted"])

        self.lang_box.configure(bg=t["border"])
        self.gen_box.configure(bg=t["border"])
        self.pkgs_outer.configure(bg=t["border"])
        self.pkgs_canvas.configure(bg=t["sidebar_bg"])
        self.pkgs_inner.configure(bg=t["sidebar_bg"])
        self.pkgs_scroll.apply_colors(t["sidebar_bg"], t["scroll_thumb"], t["scroll_hover"])

        self.lang_select_btn.apply_colors(
            t["sidebar_bg"], t["text_primary"], t["list_select_fg"], t["list_select_bg"], t["btn_active"]
        )
        self.load_zip_btn.apply_colors(
            t["sidebar_bg"], t["text_primary"], t["list_select_fg"], t["list_select_bg"], t["btn_active"]
        )
        self._rebuild_packages_list()
        _apply_windows_titlebar(self, theme)

    def _close_popup(self) -> None:
        if self._active_popup is not None:
            self._active_popup.close()
            self._active_popup = None

    def _open_lang_popup(self) -> None:
        self._close_popup()
        items = [
            ("eng (English)", lambda: self._set_ui_lang("eng")),
            ("ru (Русский)", lambda: self._set_ui_lang("ru")),
        ]
        popup = BorderlessPopup(self, items, theme=self._theme, min_width=145)
        self._active_popup = popup
        x = self.lang_box.winfo_rootx()
        y = self.lang_box.winfo_rooty() + self.lang_box.winfo_height() + 2
        popup.show_at(x, y)

    def _set_ui_lang(self, new_lang: str) -> None:
        self._ui_lang = "ru" if new_lang == "ru" else "eng"
        cur_langs, _ = _load_ide_config()
        try:
            _save_ide_config(cur_langs, self._ui_lang)
        except OSError as exc:
            self.status_lbl.configure(
                text=f"Ошибка сохранения: {exc}" if self._ui_lang == "ru" else f"Save error: {exc}",
                fg=APP_THEMES[self._theme]["prompt_err"],
            )
            return

        self._refresh_texts()
        self._rebuild_packages_list()
        self._app.on_settings_updated(switch_to_alias=None)
        self.status_lbl.configure(
            text=f"Язык сохранён: {self._ui_lang}" if self._ui_lang == "ru" else f"Language saved: {self._ui_lang}",
            fg=APP_THEMES[self._theme]["prompt_ok"],
        )

    def _on_import_zip(self) -> None:
        self._close_popup()
        title = (
            "Выберите архив генератора (.zip)"
            if self._ui_lang == "ru"
            else "Select generator archive (.zip)"
        )
        file_path = filedialog.askopenfilename(
            parent=self,
            title=title,
            initialdir=str(core.get_app_dir()),
            filetypes=[("ZIP archives", "*.zip"), ("All files", "*.*")],
        )
        if not file_path:
            return

        try:
            alias, pkg_name = _install_gen_from_zip(Path(file_path), self, ui_lang=self._ui_lang)
        except Exception as exc:
            self.status_lbl.configure(
                text=str(exc),
                fg=APP_THEMES[self._theme]["prompt_err"],
            )
            return

        self._rebuild_packages_list()
        self._app.on_settings_updated(switch_to_alias=alias)
        msg = (
            f"Загружен пакет: {alias} = {pkg_name}"
            if self._ui_lang == "ru"
            else f"Loaded package: {alias} = {pkg_name}"
        )
        self.status_lbl.configure(text=msg, fg=APP_THEMES[self._theme]["prompt_ok"])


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
        self._settings_win: SettingsWindow | None = None
        self._active_popup: BorderlessPopup | None = None
        self._toolbar_buttons: list[MinimalButton] = []
        self._compiling = False
        self._running_external = False

        self.lang_map, self.ui_lang = _load_ide_config()
        self.selected_lang: str = next(iter(self.lang_map.keys()), "cpp")

        self.total_dir = Path(core.ensure_total()).resolve()
        self.current_dir = self.total_dir

        self._build_ui()
        self._bind_keys()
        self._apply_theme("light")
        self._refresh_files()
        self._new_file(initial=True)
        self._log("Ready  •  F5 check  •  Ctrl+R run compiler  •  Ctrl+S save", kind="info")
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

        # Правая группа тулбара: Run (слева от Settings) -> Settings -> lang -> Theme
        self.theme_btn = MinimalButton(self.toolbar, "Light", self.toggle_theme, font=ui_font)
        self.theme_btn.pack(side="right", padx=(2, 16), pady=6)
        self._toolbar_buttons.append(self.theme_btn)

        self.lang_btn = MinimalButton(self.toolbar, self.selected_lang, self._show_lang_menu, font=ui_font)
        self.lang_btn.pack(side="right", padx=2, pady=6)
        self._toolbar_buttons.append(self.lang_btn)

        self.settings_btn = MinimalButton(self.toolbar, "Settings", self.action_settings, font=ui_font)
        self.settings_btn.pack(side="right", padx=2, pady=6)
        self._toolbar_buttons.append(self.settings_btn)

        self.run_btn = MinimalButton(self.toolbar, "Run", self.action_run_compiler, font=("Segoe UI", 9, "bold"))
        self.run_btn.pack(side="right", padx=2, pady=6)
        self._toolbar_buttons.append(self.run_btn)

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

        self._side_sep = tk.Frame(self._body, width=1)

        self.editor = CodeEditor(self._body, theme=self._theme)
        self.editor.pack(side="left", fill="both", expand=True)
        gen_module = self.lang_map.get(self.selected_lang, "genCpp")
        self.highlighter = _create_syntax_highlighter(gen_module, self.editor.text, theme=self._theme)
        self.highlighter.set_mode("sclt")
        self.editor.set_listener(self._on_edit)

    def _close_popup(self) -> None:
        if self._active_popup is not None:
            self._active_popup.close()
            self._active_popup = None

    def _reload_config(self) -> None:
        fresh_map, fresh_lang = _load_ide_config()
        if fresh_map:
            self.lang_map = fresh_map
            if self.selected_lang not in self.lang_map:
                self.selected_lang = next(iter(self.lang_map.keys()), "cpp")
            self.lang_btn.configure(text=self.selected_lang)
        self.ui_lang = fresh_lang

    def on_settings_updated(self, switch_to_alias: str | None = None) -> None:
        self._reload_config()
        if switch_to_alias and switch_to_alias in self.lang_map:
            self._select_lang(switch_to_alias)
        else:
            gen_name = self.lang_map.get(self.selected_lang, "genCpp")
            if self._analysis_win is not None and self._analysis_win.winfo_exists():
                self._analysis_win.set_context(gen_name, self.ui_lang)

    def action_settings(self) -> None:
        self._close_popup()
        self._reload_config()
        if self._settings_win is not None and self._settings_win.winfo_exists():
            _center_over_parent(self._settings_win, self.root, 520, 410)
            self._settings_win.lift()
            self._settings_win.focus_force()
            return
        self._settings_win = SettingsWindow(
            self.root,
            app=self,
            theme=self._theme,
            ui_lang=self.ui_lang,
        )

    def action_run_compiler(self) -> None:
        """Компиляция/запуск текущего файла через подключённый в Settings сторонний компилятор (Ctrl+R)."""
        if self._compiling or self._running_external:
            return
        self._reload_config()

        gen_module = self.lang_map.get(self.selected_lang, "genCpp")
        pkg = _clean_pkg_name(gen_module)
        compilers = _load_compilers_config()
        compiler_exe = compilers.get(pkg, "").strip()
        is_ru = self.ui_lang == "ru"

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

        ext = _get_pkg_file_ext(pkg)
        if self.current is None:
            self.total_dir.mkdir(parents=True, exist_ok=True)
            src_path = self.total_dir / f"_run_temp{ext}"
        else:
            src_path = self.current

        try:
            src_path.parent.mkdir(parents=True, exist_ok=True)
            src_path.write_text(self.editor.get_text(), encoding="utf-8")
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

        def worker() -> None:
            comp_name = compiler_path.stem.lower()
            is_interpreter = any(
                k in comp_name for k in ("python", "pypy", "node", "lua", "ruby", "php", "perl", "pwsh", "powershell")
            )
            out_bin: Path | None = None

            if is_interpreter:
                cmd = [str(compiler_path), str(src_path)]
            else:
                out_suffix = ".exe" if sys.platform == "win32" else ".out"
                out_bin = src_path.with_suffix(out_suffix)
                cmd = [str(compiler_path), str(src_path), "-o", str(out_bin)]

            creationflags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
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
                self.root.after(0, lambda: self._finish_external_run(False, str(exc)))
                return

            if proc.returncode != 0:
                err_out = (proc.stderr or proc.stdout or f"Exit code {proc.returncode}").strip()
                self.root.after(0, lambda: self._finish_external_run(False, err_out))
                return

            # Если это компилируемый язык (C/C++/Rust/Go и др.), запускаем собранный бинарник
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
                    combined = "\n".join(output_parts) if output_parts else f"Built & exited with code {run_proc.returncode}"
                    self.root.after(0, lambda: self._finish_external_run(run_proc.returncode == 0, combined))
                except Exception as exc:
                    self.root.after(0, lambda: self._finish_external_run(False, f"Run error: {exc}"))
            else:
                out_txt = (proc.stdout or proc.stderr or "Done (exit code 0)").strip()
                self.root.after(0, lambda: self._finish_external_run(True, out_txt))

        threading.Thread(target=worker, daemon=True).start()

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
        gen_name = self.lang_map.get(lang_name, "genCpp")

        cur_mode = self._detect_hl_mode(self.editor.get_text())
        self.highlighter = _create_syntax_highlighter(gen_name, self.editor.text, theme=self._theme)
        self.highlighter.set_mode(cur_mode)
        self.highlighter.refresh()

        if self._analysis_win is not None and self._analysis_win.winfo_exists():
            self._analysis_win.set_context(gen_name, self.ui_lang)
        self._update_title()
        self._log(f"Target language: {lang_name} ({gen_name}, {self.ui_lang})", kind="info")

    def _apply_theme(self, theme: str) -> None:
        self._close_popup()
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
        if self._settings_win is not None and self._settings_win.winfo_exists():
            self._settings_win.apply_theme(theme)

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
        if key in RUN_KEYS:
            self.action_run_compiler()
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
            gen_module = self.lang_map.get(self.selected_lang, "genCpp")
            ext = _get_pkg_file_ext(gen_module)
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

        gen_module = self.lang_map.get(self.selected_lang, "genCpp")
        ext = _get_pkg_file_ext(gen_module)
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
            gen_module = self.lang_map.get(self.selected_lang, "genCpp")
            ext = _get_pkg_file_ext(gen_module)
            self._log(f"New {ext} file (unsaved)", kind="info")
        self.editor.focus_text()

    def action_new(self) -> None:
        self._new_file()

    def action_save(self) -> bool:
        if self.current is None:
            gen_module = self.lang_map.get(self.selected_lang, "genCpp")
            ext = _get_pkg_file_ext(gen_module)
            name = simpledialog.askstring(
                "Save",
                f"File name ({ext}):",
                initialvalue=f"program{ext}",
                parent=self.root,
            )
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
        """Стилизованная построчная проверка синтаксиса и владения памятью (F5)."""
        if self._compiling or self._running_external:
            return
        self._reload_config()

        source_code = self.editor.get_text()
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
            err_line = _extract_error_line(err_msg)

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
        if self._compiling or self._running_external:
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
        if self._compiling or self._running_external:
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
        self._close_popup()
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
        self._close_popup()
        if self._confirm_discard():
            self.root.destroy()