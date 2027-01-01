from __future__ import annotations

import ast
import importlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

link: str = "https://github.com/ilyakirov435-coder/SCLT/wiki"


def get_app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_bundle_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS")).resolve()
    return Path(__file__).resolve().parent


def _ensure_sys_path() -> None:
    app_str = str(get_app_dir())
    if app_str not in sys.path:
        sys.path.insert(0, app_str)


_ensure_sys_path()

TOTAL_DIR = get_app_dir() / "total"
SOURCE_EXT = ".cpp"
TARGET_EXT = ".cpp"

# БАЗОВЫЕ НАСТРОЙКИ И ПАЛИТРЫ ПО УМОЛЧАНИЮ
DEFAULT_THEMES: dict[str, dict[str, str | int]] = {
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
        "anim_line_bg": "#fce7f3",
        "titlebar_color": 0x00FFFFFF,
        "border_color": 0x00FFFFFF,
        "titlebar_text": 0x00374151,
    },
    "dark": {
        "toolbar_bg": "#121212",
        "surface_bg": "#121212",
        "sidebar_bg": "#0e0e0e",
        "console_bg": "#181818",
        "border": "#1f1f1f",
        "text_primary": "#b4b4b4",
        "text_muted": "#737373",
        "btn_hover": "#1d1d1d",
        "btn_active": "#262626",
        "list_select_bg": "#332d1a",
        "list_select_fg": "#ffcc00",
        "scroll_thumb": "#272727",
        "scroll_hover": "#3e3e3e",
        "prompt_err": "#f43f5e",
        "prompt_ok": "#34d399",
        "prompt_info": "#ffcc00",
        "console_fg": "#d4d4d4",
        "anim_line_bg": "#9e0046",
        "titlebar_color": 0x00121212,
        "border_color": 0x00121212,
        "titlebar_text": 0x00B4B4B4,
    },
}


def find_root_config() -> Path | None:
    """Поиск файла конфигурации в директории ide/ и корне приложения."""
    search_dirs = (
        get_app_dir() / "ide",
        Path(__file__).resolve().parent / "ide",
        get_app_dir(),
        Path(__file__).resolve().parent,
        get_bundle_dir() / "ide",
        get_bundle_dir(),
    )
    seen: set[Path] = set()
    for base in search_dirs:
        if base in seen:
            continue
        seen.add(base)
        for name in ("config.txt", "config", "config.cfg", "config.ini"):
            cfg_path = base / name
            if cfg_path.is_file():
                return cfg_path
    return None


def load_app_config(config_path: Path | None = None) -> dict[str, Any]:
    """
    Парсит конфиг приложения формата:
      <ext>: <lang_package>   (например: cpp: genCpp или cpp = genCpp)
      LANG: ru
      THEME: dark
      UI_FONT_SIZE: 9
      UI_SMALL_FONT_SIZE: 9
      MONO_FONT_SIZE: 9
      "light": { ... },
      "dark": { ... },
    """
    cfg: dict[str, Any] = {
        "lang_packages": {"cpp": "genCpp"},
        "LANG": "ru",
        "THEME": "dark",
        "UI_FONT_FAMILY": "Segoe UI",
        "UI_FONT_SIZE": 9,
        "UI_SMALL_FONT_SIZE": 9,
        "MONO_FONT_SIZE": 9,
        "themes": {
            "light": dict(DEFAULT_THEMES["light"]),
            "dark": dict(DEFAULT_THEMES["dark"]),
        },
    }

    path = config_path or find_root_config()
    if not path or not path.is_file():
        return cfg

    try:
        raw_text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return cfg

    dict_lines: list[str] = []
    in_dict_block = False
    parsed_lang_packages: dict[str, str] = {}

    for raw_line in raw_text.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith(("#", "//")):
            continue

        # Начало блока палитр ("light": { ... или "dark": { ...)
        if not in_dict_block and (
            stripped.startswith('"light"')
            or stripped.startswith("'light'")
            or stripped.startswith('"dark"')
            or stripped.startswith("'dark'")
        ):
            in_dict_block = True

        if in_dict_block:
            dict_lines.append(raw_line)
            continue

        if stripped.endswith(";"):
            stripped = stripped[:-1].strip()

        if ":" in stripped:
            key, val = stripped.split(":", 1)
        elif "=" in stripped:
            key, val = stripped.split("=", 1)
        else:
            continue

        key = key.strip().strip("\"'")
        val = val.strip().rstrip(",").strip("\"'")

        if not key or not val:
            continue

        if key in ("UI_FONT_SIZE", "UI_SMALL_FONT_SIZE", "MONO_FONT_SIZE"):
            try:
                cfg[key] = int(val)
            except ValueError:
                pass
        elif key == "THEME":
            cfg["THEME"] = "dark" if val.lower() == "dark" else "light"
        elif key in ("LANG", "UI_FONT_FAMILY"):
            cfg[key] = val
        else:
            ext_key = key.lstrip(".").lower()
            parsed_lang_packages[ext_key] = val

    if parsed_lang_packages:
        cfg["lang_packages"] = parsed_lang_packages

    # Безопасный разбор словарей тем
    if dict_lines:
        dict_body = "\n".join(dict_lines).strip()
        if not dict_body.startswith("{"):
            dict_body = "{\n" + dict_body + "\n}"
        try:
            parsed_themes = ast.literal_eval(dict_body)
            if isinstance(parsed_themes, dict):
                for theme_name in ("light", "dark"):
                    if theme_name in parsed_themes and isinstance(parsed_themes[theme_name], dict):
                        cfg["themes"][theme_name].update(parsed_themes[theme_name])
        except Exception:
            pass

    return cfg


def save_config_option(key: str, value: str, config_path: Path | None = None) -> None:
    """Обновляет или добавляет одиночный параметр KEY: VALUE в config.txt, не затрагивая остальной файл."""
    APP_CONFIG[key] = value
    path = config_path or find_root_config()
    if path is None:
        path = get_app_dir() / "ide" / "config.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{key}: {value}\n", encoding="utf-8")
        return

    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        lines = []

    new_line = f"{key}: {value}"
    pattern = re.compile(rf"^\s*['\"]?{re.escape(key)}['\"]?\s*[:=]", re.IGNORECASE)
    in_dict_block = False
    replaced = False

    for idx, raw in enumerate(lines):
        s = raw.strip()
        if not in_dict_block and (
            s.startswith('"light"')
            or s.startswith("'light'")
            or s.startswith('"dark"')
            or s.startswith("'dark'")
        ):
            in_dict_block = True
        if in_dict_block:
            break
        if pattern.match(raw):
            lines[idx] = new_line
            replaced = True
            break

    if not replaced:
        insert_at = 0
        for idx, raw in enumerate(lines):
            s = raw.strip()
            if s.startswith(('"light"', "'light'", '"dark"', "'dark'")):
                break
            if s:
                insert_at = idx + 1
        lines.insert(insert_at, new_line)

    try:
        path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    except OSError:
        pass


APP_CONFIG: dict[str, Any] = load_app_config()
LANG_PACKAGES: dict[str, str] = APP_CONFIG["lang_packages"]
DEFAULT_GEN_MODULE: str = next(iter(LANG_PACKAGES.values()), "genCpp")
DEFAULT_LANG: str = APP_CONFIG["LANG"]


def get_gen_module_for_ext(ext: str) -> str:
    """Возвращает пакет генератора по расширению файла (например '.cpp' -> 'genCpp')."""
    clean_ext = ext.strip().lstrip(".").lower()
    return LANG_PACKAGES.get(clean_ext, DEFAULT_GEN_MODULE)


def reload_app_config(config_path: Path | None = None) -> dict[str, Any]:
    """Перечитывает конфиг и обновляет глобальные настройки и пакеты языков."""
    global DEFAULT_GEN_MODULE, DEFAULT_LANG
    new_cfg = load_app_config(config_path)

    for theme_name in ("light", "dark"):
        APP_CONFIG["themes"][theme_name].clear()
        APP_CONFIG["themes"][theme_name].update(new_cfg["themes"][theme_name])

    LANG_PACKAGES.clear()
    LANG_PACKAGES.update(new_cfg["lang_packages"])

    for key in ("LANG", "THEME", "UI_FONT_FAMILY", "UI_FONT_SIZE", "UI_SMALL_FONT_SIZE", "MONO_FONT_SIZE"):
        APP_CONFIG[key] = new_cfg[key]

    DEFAULT_GEN_MODULE = next(iter(LANG_PACKAGES.values()), "genCpp")
    DEFAULT_LANG = APP_CONFIG["LANG"]
    return APP_CONFIG


STARTER = f"""print("Hello World!");
// Ctrl + C / Ctrl + X / Ctrl + V — copy / cut / paste
// Ctrl + Z / Ctrl + Y — undo / redo
// Ctrl + A — select all
// Ctrl + + / Ctrl + - — increase / decrease font size
// Ctrl + 0 — reset font size
// Shift + arrows — select text
print("Up-to-date documentation: {link}");

// Click Run (or press Ctrl+R) to start the program
"""


def get_lang_meta(gen_module: str | None = None) -> tuple[str, str]:
    """Читает name и file из langs/<pkg>/config (или config.txt) строго через ':'."""
    pkg = (gen_module or DEFAULT_GEN_MODULE).strip()
    if pkg.endswith(".py"):
        pkg = pkg[:-3]
    if not pkg:
        pkg = DEFAULT_GEN_MODULE

    lang_name = pkg
    file_ext = TARGET_EXT

    for base in (get_app_dir(), get_bundle_dir()):
        pkg_dir = base / "langs" / pkg
        for cfg_name in ("config", "config.txt", "manifest.txt"):
            cfg_path = pkg_dir / cfg_name
            if not cfg_path.is_file():
                continue
            try:
                for raw in cfg_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                    line = raw.strip()
                    if not line or line.startswith(("#", "//")):
                        continue
                    if line.endswith(";"):
                        line = line[:-1].strip()
                    if ":" not in line:
                        continue
                    k, v = line.split(":", 1)
                    k = k.strip().lower()
                    v = v.strip().strip('"').strip("'")
                    if k == "name" and v:
                        lang_name = v
                    elif k in ("file", "ext", "extension") and v:
                        file_ext = v if v.startswith(".") else f".{v}"
                return lang_name, file_ext
            except OSError:
                continue

    return lang_name, file_ext


def ensure_total() -> Path:
    TOTAL_DIR.mkdir(parents=True, exist_ok=True)
    return TOTAL_DIR


def list_files() -> list[Path]:
    ensure_total()
    files = [
        p for p in TOTAL_DIR.iterdir()
        if p.is_file() and p.suffix == TARGET_EXT and not p.name.startswith("_analysis_")
    ]
    return sorted(files, key=lambda p: p.name.lower())


def safe_name(name: str, default_ext: str = SOURCE_EXT) -> str:
    name = name.strip().replace("\\", "/").split("/")[-1]
    name = re.sub(r"[^\w. -]+", "_", name).strip(" .")
    if not name:
        name = "program"
    if Path(name).suffix != default_ext:
        name += default_ext
    return name


def save_text(name: str, content: str) -> Path:
    ensure_total()
    path = TOTAL_DIR / safe_name(name)
    path.write_text(content, encoding="utf-8")
    return path


def load_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def copy_to_clipboard(root, text: str) -> bool:
    if root is None:
        return False
    try:
        root.clipboard_clear()
        root.clipboard_append(text)
        root.update_idletasks()
        return True
    except Exception:
        return False


def _extract_error_line(err_msg: str) -> int | None:
    m = re.search(r"(?:[Сс]трок[ае]|[Ll]ine)\s+(\d+)", err_msg)
    if m:
        return int(m.group(1))
    return None


@dataclass
class CompileResult:
    ok: bool
    error: str | None = None
    error_line: int | None = None
    cpp_path: Path | None = None
    cpp: str = ""
    prompt: str = ""
    tasks: int = 0
    copied: bool = False
    prompt_path: Path | None = None


@dataclass
class DecompileResult:
    prompt: str
    copied: bool
    prompt_path: Path | None = None


def _clean_pkg(gen_module: str | None) -> str:
    pkg = (gen_module or DEFAULT_GEN_MODULE).strip()
    if pkg.endswith(".py"):
        pkg = pkg[:-3]
    return pkg or DEFAULT_GEN_MODULE


def _load_parser_module(gen_module: str):
    _ensure_sys_path()
    pkg = _clean_pkg(gen_module)

    for mod_path in (
        f"langs.{pkg}.lang.main_parser",
        f"langs.{pkg}.lang.parser",
        f"langs.{pkg}.main_parser",
        f"langs.{pkg}.parser",
        f"langs.{pkg}",
    ):
        try:
            mod = importlib.import_module(mod_path)
            if hasattr(mod, "SCLTTranspiler"):
                return mod
        except ImportError:
            continue
    raise ImportError(f"Модуль 'parser' с классом 'SCLTTranspiler' не найден в пакете 'langs.{pkg}'.")


def _load_sim_module(gen_module: str | None = None):
    _ensure_sys_path()
    pkg = _clean_pkg(gen_module)

    for mod_path in (
        f"langs.{pkg}.lang.parser.main_sim",
        f"langs.{pkg}.lang.main_sim",
        f"langs.{pkg}.lang.parser.simulation",
        f"langs.{pkg}.lang.simulation",
        f"langs.{pkg}.main_sim",
    ):
        try:
            mod = importlib.import_module(mod_path)
            if hasattr(mod, "simulate_dsl") or hasattr(mod, "DSLSimulator"):
                return mod
        except ImportError:
            continue
    raise ImportError(f"Модуль симуляции DSL не найден в пакете 'langs.{pkg}'.")


def run_dsl_simulation(
    source_code: str,
    gen_module: str | None = None,
    lang: str | None = None,
    input_fn=None,
    output_fn=None,
    stop_event=None,
):
    """Запускает симуляцию DSL через модуль main_sim выбранного языкового пакета."""
    active_gen = _clean_pkg(gen_module)
    active_lang = lang or DEFAULT_LANG
    sim_mod = _load_sim_module(active_gen)
    simulate_fn = getattr(sim_mod, "simulate_dsl")
    return simulate_fn(
        source_code=source_code,
        lang=active_lang,
        input_fn=input_fn,
        output_fn=output_fn,
        stop_event=stop_event,
    )


def _translate_source(code: str, gen_module: str | None = None, lang: str | None = None):
    active_gen = gen_module or DEFAULT_GEN_MODULE
    active_lang = lang or DEFAULT_LANG

    parser_mod = _load_parser_module(active_gen)
    transpiler_cls = getattr(parser_mod, "SCLTTranspiler")
    try:
        transpiler = transpiler_cls(gen_module=active_gen, lang=active_lang)
    except TypeError:
        try:
            transpiler = transpiler_cls(gen_module=active_gen)
        except TypeError:
            transpiler = transpiler_cls()
    cpp = transpiler.transpile(code)
    tasks_count = getattr(transpiler, "ai_tasks_count", 0)
    tasks = [
        line.strip()[3:]
        for line in cpp.splitlines()
        if line.strip().startswith("// [AI_TASK:")
    ]
    if not tasks and tasks_count:
        tasks = [f"AI_TASK #{i + 1}" for i in range(tasks_count)]
    return type("Translation", (), {"cpp": cpp, "tasks": tasks})()


def build_comp_prompt(tr) -> str:
    return tr.cpp.rstrip() + "\n"


def compile_sclt(
    code: str,
    name: str = "program",
    root=None,
    target_path: Path | None = None,
    gen_module: str | None = None,
    lang: str | None = None,
) -> CompileResult:
    if gen_module is None:
        ext = Path(target_path).suffix if target_path else Path(name).suffix
        gen_module = get_gen_module_for_ext(ext) if ext else DEFAULT_GEN_MODULE

    try:
        tr = _translate_source(code, gen_module=gen_module, lang=lang)
    except (SyntaxError, ValueError, ImportError) as exc:
        err_msg = str(exc)
        line_no = getattr(exc, "line", None) or getattr(exc, "lineno", None) or _extract_error_line(err_msg)
        return CompileResult(ok=False, error=err_msg, error_line=line_no)

    ensure_total()
    if target_path is not None:
        cpp_path = Path(target_path)
        cpp_path.parent.mkdir(parents=True, exist_ok=True)
        cpp_path.write_text(tr.cpp, encoding="utf-8")
    else:
        cpp_path = None

    prompt = build_comp_prompt(tr)
    copied = copy_to_clipboard(root, prompt)
    prompt_path = None
    if root is not None and not copied and cpp_path is not None:
        prompt_path = cpp_path.with_name(cpp_path.stem + "_code.txt")
        prompt_path.write_text(prompt, encoding="utf-8")
    return CompileResult(
        ok=True,
        cpp_path=cpp_path,
        cpp=tr.cpp,
        prompt=prompt,
        tasks=len(tr.tasks),
        copied=copied,
        prompt_path=prompt_path,
    )


def build_decomp_prompt(cpp_code: str) -> str:
    return cpp_code.rstrip() + "\n"


def decompile_cpp(cpp_code: str, root=None) -> DecompileResult:
    prompt = build_decomp_prompt(cpp_code)
    copied = copy_to_clipboard(root, prompt)
    prompt_path = None
    if root is not None and not copied:
        ensure_total()
        prompt_path = TOTAL_DIR / "decomp_code.txt"
        prompt_path.write_text(prompt, encoding="utf-8")
    return DecompileResult(prompt=prompt, copied=copied, prompt_path=prompt_path)
