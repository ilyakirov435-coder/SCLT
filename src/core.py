from __future__ import annotations

import importlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path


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

STARTER = """// Абстрактная функция: аппаратный сбор и анализ аудио-фрейма
create afunc capture_audio_frame(buf, size):
    "hw_read" = spec("Захватить сэмплы с аудио-устройства в массив buf длиной size", buf);
    "rms_calc" = spec("Вычислить среднеквадратичную амплитуду сигнала", buf);

// Абстрактный класс: ИИ-классификатор акустических событий
create aclass acoustic_guard(energy, coords):
    "classify" = spec("Определить тип звука по энергии и вектору направления", coords);

// Функция обработки с передачей владения буфером (take)
def process_session(take samples, count):
    pos = Vec3(1.5, 0.0, 2.0);
    for i in range(3):
        call afunc capture_audio_frame(samples, count);
        call acoustic_guard(i, pos):
            if is_anomaly == true:
                print(f"Alert: acoustic anomaly detected at step {i}");
    free samples;

// Точка входа: выделение памяти, запуск сессии и очистка абстракции
alloc audio_buf = float[256];
process_session(audio_buf, 256);
free afunc capture_audio_frame;
print("Session finished cleanly.");
"""


def get_lang_meta(gen_module: str = "genCpp") -> tuple[str, str]:
    """Читает name и file из langs/<pkg>/config (или config.txt)."""
    pkg = gen_module.strip()
    if pkg.endswith(".py"):
        pkg = pkg[:-3]
    if not pkg:
        pkg = "genCpp"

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
                    if ":" in line:
                        k, v = line.split(":", 1)
                    elif "=" in line:
                        k, v = line.split("=", 1)
                    else:
                        continue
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


def _load_parser_module(gen_module: str):
    _ensure_sys_path()
    pkg = gen_module.strip()
    if pkg.endswith(".py"):
        pkg = pkg[:-3]
    if not pkg:
        pkg = "genCpp"

    for mod_path in (f"langs.{pkg}.lang.parser", f"langs.{pkg}.parser", f"langs.{pkg}"):
        try:
            mod = importlib.import_module(mod_path)
            if hasattr(mod, "SCLTTranspiler"):
                return mod
        except ImportError:
            continue
    raise ImportError(f"Модуль 'parser' с классом 'SCLTTranspiler' не найден в пакете 'langs.{pkg}'.")


def _translate_source(code: str, gen_module: str = "genCpp", lang: str = "eng"):
    parser_mod = _load_parser_module(gen_module)
    transpiler_cls = getattr(parser_mod, "SCLTTranspiler")
    try:
        transpiler = transpiler_cls(gen_module=gen_module, lang=lang)
    except TypeError:
        try:
            transpiler = transpiler_cls(gen_module=gen_module)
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
    gen_module: str = "genCpp",
    lang: str = "eng",
) -> CompileResult:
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