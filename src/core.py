from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

import parser as fql


def get_app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_bundle_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS")).resolve()
    return Path(__file__).resolve().parent


TOTAL_DIR = get_app_dir() / "total"
SOURCE_EXT = ".cpp"
TARGET_EXT = ".cpp"

STARTER = """ALLOW(iostream, string);
DENY(raw_pointers, goto);

speed = 10;

def calc_boost(base, bonus):
    return base + bonus;

CREATE AF move(direction, speed):
    "move" = arg("двигать объект в направлении", direction);
    "speed" = arg("со скоростью", speed);
    print("move end");

CREATE AC hold-down(key):
    "hold-down" = arg("зажата ли клавиша", key);

CALL AC hold-down("W"):
    direction = (0, -1);
    final_speed = calc_boost(speed, 5);
    CALL AF move(direction, final_speed);
"""

DENY_HINTS = {
    "raw_pointers": "raw_pointers = без ручных new/delete и сырых указателей внутри [AI_TASK] (используй только ALLOC/FREE)",
    "goto": "goto = без оператора goto",
    "exceptions": "exceptions = без try/throw",
}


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
    if Path(name).suffix != TARGET_EXT:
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
    m = re.search(r"[Сс]трок[ае]\s+(\d+)", err_msg)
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


def _translate_source(code: str):
    transpiler_cls = getattr(fql, "ForgeQLTranspiler", None) or getattr(fql, "IgnQLTranspiler")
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
    return fql.Translation(cpp=cpp, tasks=tasks, env=transpiler.env) if hasattr(fql, "Translation") else type(
        "Translation", (), {"cpp": cpp, "tasks": tasks, "env": transpiler.env}
    )()


def build_comp_prompt(tr) -> str:
    allow = ", ".join(tr.env.allow) if tr.env.allow else "нет"
    deny = ", ".join(tr.env.deny) if tr.env.deny else "нет"
    hints = "; ".join(DENY_HINTS[d] for d in tr.env.deny if d in DENY_HINTS)
    lines = [
        "Ты дорабатываешь C++-каркас, созданный DSL ForgeQL.",
        "Правила:",
        "1. Реализуй только маркеры [AI_TASK]; строки без маркеров, команды выделения/очистки памяти (new/delete) и структуру кода не изменяй.",
        f"2. Стандарт C++17. ALLOW: {allow}. DENY: {deny}.",
    ]
    if hints:
        lines.append(f"3. Расшифровка DENY: {hints}.")
    lines += [
        "4. Строго соблюдай комментарии [MEMORY_RULE]: освобождай память (delete / delete[]) ТОЛЬКО для параметров с take; для остальных параметров удаление памяти ЗАПРЕЩЕНО.",
        "5. Внутри [AI_TASK] запрещено создавать собственные динамические аллокации (new, delete, malloc, free) вне рамок переданных прав.",
        "6. В шаблонных функциях CREATE AF / CREATE AC реализуй логику по описаниям шагов arg(...).",
        "7. Для контекстных флагов в блоках CALL AC замени заглушку false на реальную проверку состояния.",
        "8. Ответ: только полный итоговый C++-код, без пояснений и без markdown.",
        f"Задач: {len(tr.tasks)}.",
        "=== КАРКАС C++ ===",
        tr.cpp.rstrip(),
    ]
    return "\n".join(lines) + "\n"


def compile_fql(code: str, name: str = "program", root=None, target_path: Path | None = None) -> CompileResult:
    exc_cls = getattr(fql, "IgnisSyntaxError", SyntaxError)
    try:
        tr = _translate_source(code)
    except (exc_cls, SyntaxError, ValueError) as exc:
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
        prompt_path = cpp_path.with_name(cpp_path.stem + "_ai_prompt.txt")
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


compile_ign = compile_fql


def build_decomp_prompt(cpp_code: str) -> str:
    lines = [
        "Ты переводишь C++ обратно в DSL ForgeQL.",
        "Синтаксис ForgeQL:",
        "1. Файл начинается директивами окружения:",
        "ALLOW(iostream, string);",
        "DENY(raw_pointers, goto);",
        "2. Комментарии однострочные: // текст. Отступы строго 4 пробела.",
        "3. Одиночные инструкции заканчиваются ';', заголовки блоков заканчиваются ':'.",
        '4. Типы выводятся автоматически: x = 1; x = 1.5; x = "s"; x = true; dir = (0, -1); (int, double, string, bool, Vec2).',
        "5. Ручное управление памятью (если в C++ есть new / delete):",
        "   - Выделение объекта: ALLOC player = Player(100);",
        "   - Выделение массива: ALLOC grid = int[256];",
        "   - Освобождение памяти: FREE player; (или FREE grid;)",
        "   - Если функция забирает владение указателем и сама вызывает delete внутри себя, укажи take перед аргументом: CREATE AF destroy(take entity):",
        '6. Вывод: print("текст", x); Ввод: input(x);',
        "7. Обычные функции объявляются через def:",
        "def add(a, b):",
        "    return a + b;",
        "8. Абстрактные действия (AF — могут содержать как arg(), так и обычные команды) и условия (AC — только arg()):",
        "CREATE AF move(direction, speed):",
        '    "move" = arg("двигать объект в направлении", direction);',
        '    "speed" = arg("со скоростью", speed);',
        "CREATE AC hold-down(key):",
        '    "hold-down" = arg("зажата ли клавиша", key);',
        "9. Вызовы: CALL AF move(direction, speed); и реактивные блоки условий:",
        'CALL AC hold-down("W"):',
        "    direction = (0, -1);",
        "    CALL AF move(direction, speed);",
        "10. Ветвления и циклы: if cond: / else:, while cond:, for i in range(...):",
        "Перенос: std::cout -> print, std::cin -> input, Vec2{x, y} -> (x, y), new/delete -> ALLOC/FREE,",
        "внешние действия и проверки ввода/состояния оформи через CREATE AF / CREATE AC и CALL AF / CALL AC.",
        "Ответ: только полный DSL-код, без пояснений и без markdown.",
        "=== ИСХОДНЫЙ C++ ===",
        cpp_code.rstrip(),
    ]
    return "\n".join(lines) + "\n"


def decompile_cpp(cpp_code: str, root=None) -> DecompileResult:
    prompt = build_decomp_prompt(cpp_code)
    copied = copy_to_clipboard(root, prompt)
    prompt_path = None
    if root is not None and not copied:
        ensure_total()
        prompt_path = TOTAL_DIR / "decomp_prompt.txt"
        prompt_path.write_text(prompt, encoding="utf-8")
    return DecompileResult(prompt=prompt, copied=copied, prompt_path=prompt_path)
