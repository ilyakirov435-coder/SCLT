from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parent
APP_NAME = "SCLT"
APP_VERSION = "0.0.3"

ENTRY_FILE = ROOT / "main.py"
ICONS_DIR = ROOT / "icons"
ICON_FILE = ICONS_DIR / "icon.ico" if (ICONS_DIR / "icon.ico").is_file() else (ROOT / "icon.ico")
INSTALL_ICON_FILE = (
    ICONS_DIR / "install.ico" if (ICONS_DIR / "install.ico").is_file() else (ROOT / "install.ico")
)

FONT_DIR = ROOT / "jetBrainsMono"
FONT_ZIP_FILE = (
    FONT_DIR / "JetBrainsMono-2.304.zip"
    if (FONT_DIR / "JetBrainsMono-2.304.zip").is_file()
    else next(FONT_DIR.glob("*.zip"), ROOT / "JetBrainsMono-2.304.zip")
    if FONT_DIR.is_dir()
    else (ROOT / "JetBrainsMono-2.304.zip")
)

LANGS_DIR = ROOT / "langs"
IDE_DIR = ROOT / "ide"
TOTAL_DIR = ROOT / "total"
EXTENSION_DIR = ROOT / "extension"
COMPILERS_FILE = IDE_DIR / "compilers.txt"

WORK_DIR = ROOT / "_build_tmp"
BUNDLE_DIR = WORK_DIR / "bundle"
PAYLOAD_ZIP = WORK_DIR / "payload.zip"
INSTALLER_SCRIPT = WORK_DIR / "installer_gui.py"
RUNTIME_HOOK_SCRIPT = WORK_DIR / "rthook_sclt_langs.py"
FINAL_INSTALLER = ROOT / f"{APP_NAME}_Setup_{APP_VERSION}.exe"

DEFAULT_CONFIG_TEXT = (
    "cpp: genCpp\n"
    "LANG: ru\n"
    "THEME: dark\n"
)

# Тяжёлые стандартные модули, не нужные инсталлятору (экономит ~4-6 МБ)
SETUP_EXCLUDES = [
    "unittest",
    "pydoc",
    "doctest",
    "test",
    "email",
    "http",
    "urllib",
    "xml",
    "xmlrpc",
    "ssl",
    "_ssl",
    "sqlite3",
    "ftplib",
    "imaplib",
    "poplib",
    "smtplib",
    "telnetlib",
    "asyncio",
    "multiprocessing",
    "concurrent",
    "difflib",
    "pdb",
    "numpy",
    "pandas",
    "PIL",
]

# Базовые исключения для основного приложения (не затрагивающие tkinter/stdlib IDE)
APP_EXCLUDES = [
    "unittest",
    "pydoc",
    "doctest",
    "test",
    "sqlite3",
    "pdb",
    "numpy",
    "pandas",
    "matplotlib",
    "scipy",
    "torch",
]

# Оставляем только базовые начертания шрифта вместо всех 30+ вариантов из архива
ESSENTIAL_FONT_NAMES = {
    "jetbrainsmono-regular.ttf",
    "jetbrainsmono-bold.ttf",
    "jetbrainsmono-italic.ttf",
    "jetbrainsmono-bolditalic.ttf",
    "jetbrainsmono-medium.ttf",
}


def _add_with_parents(imports: list[str], mod_name: str) -> None:
    """Добавляет модуль и ВСЕ его родительские пакеты (важно для namespace-пакетов)."""
    parts = mod_name.split(".")
    for i in range(1, len(parts) + 1):
        parent = ".".join(parts[:i])
        if parent and parent not in imports:
            imports.append(parent)


def ensure_pyinstaller() -> None:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("Installing PyInstaller...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])


def collect_ide_hidden_imports() -> list[str]:
    imports: list[str] = []
    # Базовые корни — важно явно указать ide.windows (namespace-пакет без __init__.py).
    for mod in (
        "core",
        "ide",
        "ide.mine_ide",
        "ide.windows",
        "ide.windows.main_window",
        "ide.windows.analysis",
        "ide.windows.settings",
        "ide.windows.editor",
        "ide.windows.dsl_test",
        "ide.windows.dcl",
    ):
        _add_with_parents(imports, mod)

    if IDE_DIR.is_dir():
        for py_file in sorted(IDE_DIR.rglob("*.py")):
            if py_file.name == "__init__.py":
                rel_pkg = py_file.parent.relative_to(ROOT)
                mod_name = ".".join(rel_pkg.parts)
            else:
                rel_mod = py_file.with_suffix("").relative_to(ROOT)
                mod_name = ".".join(rel_mod.parts)
            _add_with_parents(imports, mod_name)
    return imports


def collect_lang_hidden_imports() -> list[str]:
    imports: list[str] = []
    # Явно добавляем корни, модули верхнего уровня (dsl_test, highlighter, main_inspector, prompts)
    # и промежуточные namespace-пакеты.
    for mod in (
        "langs",                                     # namespace
        "langs.genCpp",
        "langs.genCpp.dsl_test",
        "langs.genCpp.highlighter",
        "langs.genCpp.log",
        "langs.genCpp.main_inspector",
        "langs.genCpp.prompts",
        "langs.genCpp.inspector",                    # namespace
        "langs.genCpp.inspector.cpp_lexer",
        "langs.genCpp.inspector.report",
        "langs.genCpp.inspector.validator_cpp",
        "langs.genCpp.lang",                         # namespace
        "langs.genCpp.lang.main_parser",
        "langs.genCpp.lang.compiler",
        "langs.genCpp.lang.decompiler",
        "langs.genCpp.lang.validator",
        "langs.genCpp.lang.parser",                  # namespace
        "langs.genCpp.lang.parser.main_sim",
        "langs.genCpp.lang.parser.blocks",
        "langs.genCpp.lang.parser.expr",
        "langs.genCpp.lang.parser.importer",
        "langs.genCpp.lang.parser.statements",
        "langs.genCpp.lang.parser.simulation",       # namespace
        "langs.genCpp.lang.parser.simulation.sim_models",
        "langs.genCpp.lang.parser.simulation.sim_expr",
        "langs.genCpp.lang.parser.simulation.sim_exec",
    ):
        _add_with_parents(imports, mod)

    if LANGS_DIR.exists():
        for pkg_dir in sorted(LANGS_DIR.iterdir()):
            if not pkg_dir.is_dir() or pkg_dir.name.startswith(("__", ".")):
                continue
            for py_file in sorted(pkg_dir.rglob("*.py")):
                if py_file.name == "__init__.py":
                    rel_pkg = py_file.parent.relative_to(LANGS_DIR)
                    mod_name = "langs." + ".".join(rel_pkg.parts)
                else:
                    rel_mod = py_file.with_suffix("").relative_to(LANGS_DIR)
                    mod_name = "langs." + ".".join(rel_mod.parts)
                _add_with_parents(imports, mod_name)
    return imports


def write_runtime_hook(hook_path: Path) -> None:
    """
    Перехватывает импорт пакета langs.* в замороженном .exe так, чтобы Python
    всегда загружал актуальные .py файлы из папки langs/ рядом с SCLT.exe
    (или из _MEIPASS/langs) в обход встроенного PYZ-архива PyInstaller,
    а также добавляет в sys.path нужные подкаталоги langs/<pkg>/lang и parser
    в строгом порядке без перекрытия одноимённых модулей.
    """
    hook_code = '''from __future__ import annotations

import importlib.abc
import importlib.machinery
import importlib.util
from pathlib import Path
import sys


def _find_external_langs_root() -> Path | None:
    bases: list[Path] = []
    if getattr(sys, "frozen", False):
        bases.append(Path(sys.executable).resolve().parent)
        if hasattr(sys, "_MEIPASS"):
            bases.append(Path(getattr(sys, "_MEIPASS")).resolve())
    else:
        bases.append(Path(__file__).resolve().parent)

    for base in bases:
        if (base / "langs").is_dir():
            return base
    return None


class _ExternalLangsFinder(importlib.abc.MetaPathFinder):
    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir

    def find_spec(self, fullname: str, path=None, target=None):
        if fullname != "langs" and not fullname.startswith("langs."):
            return None
        rel = Path(*fullname.split("."))
        pkg_dir = self.base_dir / rel
        init_py = pkg_dir / "__init__.py"
        if init_py.is_file():
            return importlib.util.spec_from_file_location(
                fullname,
                str(init_py),
                submodule_search_locations=[str(pkg_dir)],
            )
        mod_py = self.base_dir / rel.with_suffix(".py")
        if mod_py.is_file():
            return importlib.util.spec_from_file_location(fullname, str(mod_py))
        if pkg_dir.is_dir():
            spec = importlib.machinery.ModuleSpec(fullname, loader=None, is_package=True)
            spec.submodule_search_locations = [str(pkg_dir)]
            return spec
        return None


def _register_lang_paths() -> None:
    base = _find_external_langs_root()
    if base is None:
        return

    base_str = str(base)
    if base_str in sys.path:
        sys.path.remove(base_str)
    sys.path.insert(0, base_str)

    # Ставим файловый finder для langs.* раньше PyInstaller FrozenImporter
    if not any(isinstance(f, _ExternalLangsFinder) for f in sys.meta_path):
        sys.meta_path.insert(0, _ExternalLangsFinder(base))

    # Удаляем уже закэшированные замороженные модули langs, если они успели попасть в sys.modules
    for mod_key in [k for k in sys.modules if k == "langs" or k.startswith("langs.")]:
        del sys.modules[mod_key]

    langs_dir = base / "langs"
    for pkg_dir in sorted(langs_dir.iterdir()):
        if not pkg_dir.is_dir() or pkg_dir.name.startswith(("__", ".")):
            continue
        # Строгий порядок: сначала parser и simulation, затем lang и inspector
        for sub_dir in (
            pkg_dir / "lang" / "parser",
            pkg_dir / "lang" / "parser" / "simulation",
            pkg_dir / "lang",
            pkg_dir / "inspector",
            pkg_dir,
        ):
            if sub_dir.is_dir():
                s = str(sub_dir)
                if s not in sys.path:
                    sys.path.append(s)


_register_lang_paths()
'''
    hook_path.write_text(hook_code, encoding="utf-8")


def find_source_config() -> Path | None:
    """Ищет актуальный config.txt в ide/ или корне проекта."""
    candidates = (
        IDE_DIR / "config.txt",
        ROOT / "config.txt",
        IDE_DIR / "config",
        ROOT / "config",
    )
    for path in candidates:
        if path.is_file():
            return path
    return None


def ensure_source_ide_config() -> Path:
    """Гарантирует наличие актуального config.txt с параметрами LANG и THEME."""
    IDE_DIR.mkdir(parents=True, exist_ok=True)
    target_cfg = IDE_DIR / "config.txt"
    existing = find_source_config()

    if existing is None:
        target_cfg.write_text(DEFAULT_CONFIG_TEXT, encoding="utf-8")
        return target_cfg

    raw = existing.read_text(encoding="utf-8", errors="ignore")
    lines = raw.splitlines()
    has_lang = any(
        line.strip().lower().startswith(("lang:", "lang=", '"lang"', "'lang'"))
        for line in lines
    )
    has_theme = any(
        line.strip().lower().startswith(("theme:", "theme=", '"theme"', "'theme'"))
        for line in lines
    )

    if not has_lang or not has_theme:
        insert_idx = 0
        for idx, line in enumerate(lines):
            s = line.strip()
            if s.startswith(('"light"', "'light'", '"dark"', "'dark")):
                break
            if s:
                insert_idx = idx + 1
        if not has_lang:
            lines.insert(insert_idx, "LANG: ru")
            insert_idx += 1
        if not has_theme:
            lines.insert(insert_idx, "THEME: dark")
        raw = "\n".join(lines).rstrip() + "\n"

    target_cfg.write_text(raw, encoding="utf-8")
    return target_cfg


def extract_jetbrains_fonts(target_dir: Path) -> int:
    """Извлекает только основные .ttf начертания JetBrains Mono из архива (экономит ~10 МБ)."""
    if not FONT_ZIP_FILE.is_file():
        print(f"[WARN] Font archive not found: {FONT_ZIP_FILE}")
        return 0

    dst_fonts = target_dir / "fonts"
    dst_fonts.mkdir(parents=True, exist_ok=True)
    extracted = 0

    with zipfile.ZipFile(FONT_ZIP_FILE, "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            member_path = Path(member.filename)
            if "__MACOSX" in member_path.parts or member_path.name.startswith("."):
                continue
            if member_path.name.lower() not in ESSENTIAL_FONT_NAMES:
                continue
            out_file = dst_fonts / member_path.name
            if out_file.exists():
                continue
            with zf.open(member, "r") as src, open(out_file, "wb") as dst:
                shutil.copyfileobj(src, dst)
            extracted += 1

    if extracted == 0:
        print(f"[WARN] No essential JetBrains Mono files found in {FONT_ZIP_FILE}. "
              f"Expected one of: {sorted(ESSENTIAL_FONT_NAMES)}")
    else:
        print(f"[OK] Extracted {extracted} essential JetBrains Mono font files into bundle.")
    return extracted


def prepare_bundle_files(target_dir: Path) -> None:
    src_cfg = ensure_source_ide_config()

    # 1. Папка total
    dst_total = target_dir / "total"
    dst_total.mkdir(parents=True, exist_ok=True)
    if TOTAL_DIR.is_dir():
        for item in TOTAL_DIR.iterdir():
            if item.name.startswith(("_analysis_", "_run_temp")):
                continue
            dst_item = dst_total / item.name
            if item.is_dir():
                if not dst_item.exists():
                    shutil.copytree(item, dst_item)
            elif not dst_item.exists():
                shutil.copy2(item, dst_item)

    # 2. Папка extension
    dst_ext = target_dir / "extension"
    dst_ext.mkdir(parents=True, exist_ok=True)
    if EXTENSION_DIR.is_dir():
        for item in EXTENSION_DIR.iterdir():
            if item.name == "__pycache__":
                continue
            dst_item = dst_ext / item.name
            if item.is_dir():
                if dst_item.exists():
                    shutil.rmtree(dst_item, ignore_errors=True)
                shutil.copytree(
                    item,
                    dst_item,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
                )
            else:
                shutil.copy2(item, dst_item)

    # 3. Конфиги IDE: единый источник истины — ide/config.txt
    dst_ide = target_dir / "ide"
    dst_ide.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_cfg, dst_ide / "config.txt")

    root_dup_cfg = target_dir / "config.txt"
    if root_dup_cfg.exists():
        root_dup_cfg.unlink()

    dst_compilers = dst_ide / "compilers.txt"
    if COMPILERS_FILE.is_file():
        shutil.copy2(COMPILERS_FILE, dst_compilers)
    elif not dst_compilers.exists():
        dst_compilers.write_text("", encoding="utf-8")

    # 4. Внешняя папка langs/ — полный набор .py, чтобы была возможность править на месте.
    #    Но namespace-родители всё равно должны быть в PYZ (см. collect_lang_hidden_imports).
    if LANGS_DIR.is_dir():
        dst_langs = target_dir / "langs"
        if dst_langs.exists():
            shutil.rmtree(dst_langs, ignore_errors=True)
        shutil.copytree(
            LANGS_DIR,
            dst_langs,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
        )

    # 5. Иконка приложения
    if ICON_FILE.is_file():
        shutil.copy2(ICON_FILE, target_dir / "icon.ico")

    # 6. Шрифты JetBrains Mono из архива
    extract_jetbrains_fonts(target_dir)


def pack_payload_zip(bundle_dir: Path, zip_path: Path) -> None:
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for file_path in sorted(bundle_dir.rglob("*")):
            if file_path.is_file():
                arcname = file_path.relative_to(bundle_dir).as_posix()
                zf.write(file_path, arcname)


def write_installer_script(script_path: Path) -> None:
    code = f'''from __future__ import annotations

import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox
import winreg
import zipfile

APP_NAME = "{APP_NAME}"
APP_VERSION = "{APP_VERSION}"


def _get_bundle_root() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parent


def _get_payload_path() -> Path:
    return _get_bundle_root() / "payload.zip"


def _apply_installer_icon(win: tk.Tk) -> None:
    base = _get_bundle_root()
    for name in ("install.ico", "icon.ico"):
        ico = base / name
        if ico.is_file():
            try:
                win.iconbitmap(default=str(ico))
                return
            except Exception:
                pass


def _enable_dpi() -> None:
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def _default_install_dir() -> Path:
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        return Path(local_app) / "Programs" / APP_NAME
    return Path.home() / APP_NAME


def _install_fonts_windows(fonts_dir: Path) -> int:
    """Устанавливает шрифты .ttf/.otf для текущего пользователя Windows без прав администратора."""
    if sys.platform != "win32" or not fonts_dir.is_dir():
        return 0

    local_app = os.environ.get("LOCALAPPDATA")
    if not local_app:
        return 0

    user_fonts_dir = Path(local_app) / "Microsoft" / "Windows" / "Fonts"
    user_fonts_dir.mkdir(parents=True, exist_ok=True)

    reg_path = r"Software\\Microsoft\\Windows NT\\CurrentVersion\\Fonts"
    installed = 0

    try:
        key = winreg.CreateKey(winreg.HKEY_CURRENT_USER, reg_path)
    except OSError:
        key = None

    try:
        for font_file in sorted(fonts_dir.iterdir()):
            if not font_file.is_file() or font_file.suffix.lower() not in (".ttf", ".otf"):
                continue
            dest_font = user_fonts_dir / font_file.name
            try:
                shutil.copy2(font_file, dest_font)
            except OSError:
                if not dest_font.exists():
                    continue

            try:
                ctypes.windll.gdi32.AddFontResourceW(str(dest_font))
            except Exception:
                pass

            if key is not None:
                font_type = "TrueType" if dest_font.suffix.lower() == ".ttf" else "OpenType"
                reg_name = f"{{dest_font.stem}} ({{font_type}})"
                try:
                    winreg.SetValueEx(key, reg_name, 0, winreg.REG_SZ, str(dest_font))
                except OSError:
                    pass

            installed += 1
    finally:
        if key is not None:
            winreg.CloseKey(key)

    if installed > 0:
        try:
            ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001D, 0, 0, 0x0002, 1000, None)
        except Exception:
            pass

    return installed


def _create_shortcut_windows(target_exe: Path, shortcut_path: Path, work_dir: Path, icon_path: Path | None) -> None:
    shortcut_path.parent.mkdir(parents=True, exist_ok=True)
    icon_loc = str(icon_path) if (icon_path and icon_path.exists()) else str(target_exe)
    ps_cmd = (
        f'$ws = New-Object -ComObject WScript.Shell; '
        f'$s = $ws.CreateShortcut("{{shortcut_path}}"); '
        f'$s.TargetPath = "{{target_exe}}"; '
        f'$s.WorkingDirectory = "{{work_dir}}"; '
        f'$s.IconLocation = "{{icon_loc}}"; '
        f'$s.Save()'
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd],
        creationflags=0x08000000,
        check=False,
    )


class SetupWizard(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        if sys.platform == "win32":
            try:
                dpi = self.winfo_fpixels("1i")
                if dpi > 0:
                    self.tk.call("tk", "scaling", dpi / 72.0)
            except tk.TclError:
                pass

        self.title(f"{{APP_NAME}} v{{APP_VERSION}} — Установка")
        self.resizable(False, False)
        self.configure(bg="#1c1c1c")
        _apply_installer_icon(self)

        self.dir_var = tk.StringVar(value=str(_default_install_dir()))
        self.fonts_var = tk.BooleanVar(value=True)
        self.desktop_var = tk.BooleanVar(value=True)
        self.startmenu_var = tk.BooleanVar(value=True)
        self.launch_var = tk.BooleanVar(value=True)
        self.keep_config_var = tk.BooleanVar(value=True)
        self._installing = False

        root_frm = tk.Frame(self, bg="#1c1c1c")
        root_frm.pack(fill="both", expand=True, padx=24, pady=20)

        tk.Label(
            root_frm,
            text=f"Установка {{APP_NAME}} {{APP_VERSION}}",
            font=("Segoe UI", 13, "bold"),
            bg="#1c1c1c",
            fg="#f3f4f6",
            anchor="w",
        ).pack(fill="x")

        tk.Label(
            root_frm,
            text="Будут установлены: SCLT.exe, шрифт JetBrains Mono, total, extension, langs и настройки IDE.",
            font=("Segoe UI", 9),
            bg="#1c1c1c",
            fg="#9ca3af",
            anchor="w",
            wraplength=500,
            justify="left",
        ).pack(fill="x", pady=(4, 14))

        tk.Label(
            root_frm,
            text="Папка установки:",
            font=("Segoe UI", 9),
            bg="#1c1c1c",
            fg="#d1d5db",
            anchor="w",
        ).pack(fill="x")

        path_row = tk.Frame(root_frm, bg="#1c1c1c")
        path_row.pack(fill="x", pady=(4, 12))

        self.entry = tk.Entry(
            path_row,
            textvariable=self.dir_var,
            font=("Segoe UI", 9),
            bg="#262626",
            fg="#f3f4f6",
            insertbackground="#f3f4f6",
            relief="flat",
            highlightthickness=1,
            highlightbackground="#333333",
            highlightcolor="#3b82f6",
        )
        self.entry.pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 8))

        self.browse_btn = tk.Button(
            path_row,
            text="Обзор...",
            command=self._browse,
            font=("Segoe UI", 9),
            bg="#2a2a2a",
            fg="#e5e7eb",
            activebackground="#374151",
            activeforeground="#ffffff",
            relief="flat",
            padx=12,
            pady=4,
            cursor="hand2",
        )
        self.browse_btn.pack(side="right")

        opts = tk.Frame(root_frm, bg="#1c1c1c")
        opts.pack(fill="x", pady=(0, 14))

        for var, label in (
            (self.fonts_var, "Установить шрифт JetBrains Mono в систему"),
            (self.keep_config_var, "Сохранить существующий config.txt при обновлении"),
            (self.desktop_var, "Создать ярлык на Рабочем столе"),
            (self.startmenu_var, "Добавить в меню Пуск"),
            (self.launch_var, "Запустить SCLT после установки"),
        ):
            tk.Checkbutton(
                opts,
                text=label,
                variable=var,
                font=("Segoe UI", 9),
                bg="#1c1c1c",
                fg="#d1d5db",
                selectcolor="#262626",
                activebackground="#1c1c1c",
                activeforeground="#ffffff",
                highlightthickness=0,
                bd=0,
            ).pack(anchor="w", pady=1)

        sep = tk.Frame(root_frm, height=1, bg="#2a2a2a")
        sep.pack(fill="x", pady=(0, 12))

        bottom = tk.Frame(root_frm, bg="#1c1c1c")
        bottom.pack(fill="x")

        self.status_lbl = tk.Label(
            bottom,
            text="Готово к установке",
            font=("Segoe UI", 8),
            bg="#1c1c1c",
            fg="#9ca3af",
            anchor="w",
        )
        self.status_lbl.pack(side="left", fill="x", expand=True)

        self.install_btn = tk.Button(
            bottom,
            text="Установить",
            command=self._start_install,
            font=("Segoe UI", 9, "bold"),
            bg="#2563eb",
            fg="#ffffff",
            activebackground="#1d4ed8",
            activeforeground="#ffffff",
            relief="flat",
            padx=20,
            pady=6,
            cursor="hand2",
        )
        self.install_btn.pack(side="right")

        self.update_idletasks()
        w = max(560, self.winfo_reqwidth())
        h = max(410, self.winfo_reqheight())
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        self.geometry(f"{{w}}x{{h}}+{{max(0, (sw - w) // 2)}}+{{max(0, (sh - h) // 2)}}")

        if sys.platform == "win32":
            try:
                hwnd = ctypes.windll.user32.GetParent(self.winfo_id()) or self.winfo_id()
                dark = ctypes.c_int(1)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 20, ctypes.byref(dark), 4)
                col = ctypes.c_uint(0x001C1C1C)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 35, ctypes.byref(col), 4)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 34, ctypes.byref(col), 4)
            except Exception:
                pass

    def _browse(self) -> None:
        chosen = filedialog.askdirectory(parent=self, initialdir=self.dir_var.get())
        if chosen:
            p = Path(chosen)
            if p.name.lower() != APP_NAME.lower():
                p = p / APP_NAME
            self.dir_var.set(str(p))

    def _start_install(self) -> None:
        if self._installing:
            return
        raw_dir = self.dir_var.get().strip()
        if not raw_dir:
            messagebox.showerror(APP_NAME, "Укажите папку установки.", parent=self)
            return

        target_dir = Path(raw_dir)
        keep_existing_cfg = bool(self.keep_config_var.get())
        self._installing = True
        self.install_btn.configure(state="disabled")
        self.browse_btn.configure(state="disabled")
        self.entry.configure(state="disabled")
        self.status_lbl.configure(text="Распаковка файлов...", fg="#60a5fa")

        def worker() -> None:
            try:
                payload_zip = _get_payload_path()
                if not payload_zip.is_file():
                    raise FileNotFoundError(f"Архив данных не найден: {{payload_zip}}")

                target_dir.mkdir(parents=True, exist_ok=True)
                old_root_cfg = target_dir / "config.txt"
                if old_root_cfg.is_file() and (target_dir / "ide" / "config.txt").is_file():
                    try:
                        old_root_cfg.unlink()
                    except OSError:
                        pass

                # Полностью очищаем старую папку langs/ перед распаковкой, чтобы не оставались устаревшие файлы
                old_langs_dir = target_dir / "langs"
                if old_langs_dir.is_dir():
                    shutil.rmtree(old_langs_dir, ignore_errors=True)

                with zipfile.ZipFile(payload_zip, "r") as zf:
                    for member in zf.infolist():
                        if member.is_dir():
                            continue
                        rel_path = Path(member.filename)
                        dest = target_dir / rel_path
                        dest.parent.mkdir(parents=True, exist_ok=True)

                        if dest.exists():
                            if dest.parts[-2:-1] == ("total",) or dest.name == "compilers.txt":
                                continue
                            if keep_existing_cfg and dest.name == "config.txt" and dest.parts[-2:-1] == ("ide",):
                                continue

                        with zf.open(member, "r") as src, open(dest, "wb") as dst:
                            shutil.copyfileobj(src, dst)

                if sys.platform == "win32" and self.fonts_var.get():
                    self.after(0, lambda: self.status_lbl.configure(text="Установка шрифта JetBrains Mono...", fg="#60a5fa"))
                    _install_fonts_windows(target_dir / "fonts")

                exe_path = target_dir / f"{{APP_NAME}}.exe"
                ico_path = target_dir / "icon.ico"

                if sys.platform == "win32":
                    if self.desktop_var.get():
                        desktop_lnk = Path(os.path.expanduser("~")) / "Desktop" / f"{{APP_NAME}}.lnk"
                        _create_shortcut_windows(exe_path, desktop_lnk, target_dir, ico_path)
                    if self.startmenu_var.get():
                        appdata = os.environ.get("APPDATA")
                        if appdata:
                            start_lnk = (
                                Path(appdata)
                                / "Microsoft"
                                / "Windows"
                                / "Start Menu"
                                / "Programs"
                                / f"{{APP_NAME}}.lnk"
                            )
                            _create_shortcut_windows(exe_path, start_lnk, target_dir, ico_path)

                self.after(0, lambda: self._on_done(exe_path))
            except Exception as exc:
                self.after(0, lambda: self._on_error(str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _on_done(self, exe_path: Path) -> None:
        self.status_lbl.configure(text="Установка завершена!", fg="#34d399")
        if self.launch_var.get() and exe_path.is_file():
            try:
                subprocess.Popen([str(exe_path)], cwd=str(exe_path.parent))
            except Exception:
                pass
            self.destroy()
        else:
            messagebox.showinfo(APP_NAME, f"{{APP_NAME}} v{{APP_VERSION}} успешно установлен в:\\n{{exe_path.parent}}", parent=self)
            self.destroy()

    def _on_error(self, err_msg: str) -> None:
        self._installing = False
        self.install_btn.configure(state="normal")
        self.browse_btn.configure(state="normal")
        self.entry.configure(state="normal")
        self.status_lbl.configure(text="Ошибка установки", fg="#f43f5e")
        messagebox.showerror(APP_NAME, f"Не удалось установить {{APP_NAME}}:\\n{{err_msg}}", parent=self)


if __name__ == "__main__":
    _enable_dpi()
    app = SetupWizard()
    app.mainloop()
'''
    script_path.write_text(code, encoding="utf-8")


def cleanup_artifacts() -> None:
    for folder in ("_build_tmp", "release", "build", "dist", "__pycache__"):
        target = ROOT / folder
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
    for spec in ROOT.glob("*.spec"):
        spec.unlink(missing_ok=True)


def build() -> None:
    if sys.platform != "win32":
        print("This installer builder is configured for Windows (.exe).")
        sys.exit(1)

    if not ENTRY_FILE.is_file():
        print(f"Entry file not found: {ENTRY_FILE}")
        sys.exit(1)

    ensure_pyinstaller()
    ensure_source_ide_config()

    cleanup_artifacts()
    if FINAL_INSTALLER.exists():
        FINAL_INSTALLER.unlink()

    BUNDLE_DIR.mkdir(parents=True, exist_ok=True)
    write_runtime_hook(RUNTIME_HOOK_SCRIPT)

    hidden_imports = collect_ide_hidden_imports()
    hidden_imports.extend(collect_lang_hidden_imports())
    # Дедупликация с сохранением порядка
    seen: set[str] = set()
    hidden_imports = [m for m in hidden_imports if not (m in seen or seen.add(m))]

    cmd_app = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--paths",
        str(ROOT),
        "--runtime-hook",
        str(RUNTIME_HOOK_SCRIPT),
        "--distpath",
        str(BUNDLE_DIR),
        "--workpath",
        str(WORK_DIR / "pyi_app_work"),
        "--specpath",
        str(WORK_DIR),
        "--name",
        APP_NAME,
    ]
    for mod in hidden_imports:
        cmd_app.extend(["--hidden-import", mod])
    for excl in APP_EXCLUDES:
        cmd_app.extend(["--exclude-module", excl])

    if ICON_FILE.is_file():
        cmd_app.extend(["--icon", str(ICON_FILE)])
        cmd_app.extend(["--add-data", f"{ICON_FILE};."])

    # Упаковываем папку langs как единое дерево данных _MEIPASS/langs (без дублирования в корень _MEIPASS),
    # чтобы в _MEIPASS не создавались пустые верхнеуровневые заглушки вроде _MEI.../validator.py.
    if LANGS_DIR.is_dir():
        cmd_app.extend(["--add-data", f"{LANGS_DIR};langs"])

    cmd_app.append(str(ENTRY_FILE))

    try:
        print(f"=== [1/3] Building {APP_NAME}.exe v{APP_VERSION} ===")
        subprocess.check_call(cmd_app, cwd=str(ROOT))

        built_app = BUNDLE_DIR / f"{APP_NAME}.exe"
        if not built_app.is_file():
            raise RuntimeError(f"Failed to build {APP_NAME}.exe")

        print("=== [2/3] Packing SCLT.exe + JetBrains Mono + total + extension + langs ===")
        prepare_bundle_files(BUNDLE_DIR)
        pack_payload_zip(BUNDLE_DIR, PAYLOAD_ZIP)
        write_installer_script(INSTALLER_SCRIPT)

        print(f"=== [3/3] Building standalone Windows installer {FINAL_INSTALLER.name} ===")
        setup_icon = INSTALL_ICON_FILE if INSTALL_ICON_FILE.is_file() else ICON_FILE
        cmd_setup = [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--onefile",
            "--windowed",
            "--distpath",
            str(ROOT),
            "--workpath",
            str(WORK_DIR / "pyi_setup_work"),
            "--specpath",
            str(WORK_DIR),
            "--add-data",
            f"{PAYLOAD_ZIP};.",
            "--name",
            FINAL_INSTALLER.stem,
        ]
        for excl in SETUP_EXCLUDES:
            cmd_setup.extend(["--exclude-module", excl])
        if setup_icon.is_file():
            cmd_setup.extend(["--icon", str(setup_icon)])
            cmd_setup.extend(["--add-data", f"{setup_icon};."])
        cmd_setup.append(str(INSTALLER_SCRIPT))

        subprocess.check_call(cmd_setup, cwd=str(ROOT))
    finally:
        cleanup_artifacts()

    if FINAL_INSTALLER.is_file():
        size_mb = FINAL_INSTALLER.stat().st_size / (1024 * 1024)
        print(f"\n[OK] Standalone Windows installer ready: {FINAL_INSTALLER} ({size_mb:.2f} MB)")
    else:
        print("Installer build failed.")
        sys.exit(1)


if __name__ == "__main__":
    build()
