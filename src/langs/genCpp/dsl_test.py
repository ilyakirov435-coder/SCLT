from __future__ import annotations

import re

# Маркеры скомпилированного C++ / сторонних языков, которые не являются SCLT DSL
CPP_INDICATORS_RE = re.compile(
    r"(^\s*#\s*include\b"
    r"|^\s*using\s+namespace\b"
    r"|\bint\s+main\s*\("
    r"|\bstd::"
    r"|\btemplate\s*<"
    r"|^\s*(?:class|struct|enum)\s+[A-Za-z_][A-Za-z0-9_]*\s*\{"
    r"|//\s*\[AI_TASK:"
    r"|//\s*\[MEMORY_RULE:)",
    re.MULTILINE,
)

# Характерные конструкции SCLT DSL
DSL_INDICATORS_RE = re.compile(
    r"(^\s*(?:func|trigger|abstract|const|stack|alloc|free|import|from)\b"
    r"|\b(?:arg|input|print|Vec2|Vec3|take)\s*\("
    r"|^\s*@[A-Za-z_][A-Za-z0-9_]*\s*\()",
    re.MULTILINE,
)


def _strip_comments_and_strings(code: str) -> str:
    """Очищает комментарии и строковые литералы для точного подсчёта скобок и маркеров."""
    pattern = re.compile(
        r'("""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|//[^\n]*|#[^\n]*)',
        re.MULTILINE,
    )
    return pattern.sub(" ", code)


def is_valid_dsl_code(source_code: str) -> bool:
    """Проверяет, является ли переданный текст кодом на SCLT DSL, а не C++."""
    stripped = source_code.strip()
    if not stripped:
        return True

    if CPP_INDICATORS_RE.search(stripped):
        return False

    if DSL_INDICATORS_RE.search(stripped):
        return True

    # Простой скрипт на DSL (присваивания, if/elif/else, while/for, вызовы функций)
    cleaned = _strip_comments_and_strings(stripped)
    if re.search(r"\b(?:void|int|double|float|char|bool|auto)\s+[A-Za-z_][A-Za-z0-9_]*\s*\(", cleaned):
        return False
    if "{" in cleaned or "}" in cleaned:
        # Фигурные скобки без словарей/множеств чаще всего говорят о C-подобном синтаксисе
        if not re.search(r"=\s*\{", cleaned):
            return False

    return True


def _check_brackets_balance(source_code: str, is_ru: bool) -> tuple[bool, str, int | None]:
    """Проверяет баланс скобок (), [] в DSL-коде с точным номером строки."""
    pairs = {")": "(", "]": "["}
    stack: list[tuple[str, int]] = []

    in_str: str | None = None
    escape = False

    for line_no, line in enumerate(source_code.splitlines(), start=1):
        i = 0
        n = len(line)
        while i < n:
            ch = line[i]
            if in_str is not None:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == in_str:
                    in_str = None
                i += 1
                continue

            if ch in ('"', "'"):
                in_str = ch
                i += 1
                continue

            if ch == "#" or (ch == "/" and i + 1 < n and line[i + 1] == "/"):
                break

            if ch in ("(", "["):
                stack.append((ch, line_no))
            elif ch in pairs:
                if not stack or stack[-1][0] != pairs[ch]:
                    msg = (
                        f"Строка {line_no}: Лишняя или непарная закрывающая скобка '{ch}'."
                        if is_ru
                        else f"Line {line_no}: Unmatched closing bracket '{ch}'."
                    )
                    return False, msg, line_no
                stack.pop()
            i += 1

    if stack:
        open_ch, open_line = stack[-1]
        msg = (
            f"Строка {open_line}: Незакрытая скобка '{open_ch}'."
            if is_ru
            else f"Line {open_line}: Unclosed bracket '{open_ch}'."
        )
        return False, msg, open_line

    return True, "", None


def validate_dsl_before_sim(
    source_code: str,
    ui_lang: str = "eng",
) -> tuple[bool, str, int | None]:
    """
    Выполняет предварительную проверку кода перед запуском окна симуляции DCL.
    Возвращает (ok, error_message, error_line).
    """
    is_ru = (ui_lang or "eng").strip().lower() in ("ru", "rus", "russian")

    if not source_code or not source_code.strip():
        msg = (
            "Редактор пуст — нечего запускать в симуляторе DSL."
            if is_ru
            else "Editor is empty — nothing to run in DSL simulator."
        )
        return False, msg, None

    if not is_valid_dsl_code(source_code):
        msg = (
            "Текущий код не является SCLT DSL (обнаружен C++ или другой целевой язык). "
            "Для запуска C++ выполните Decomp или переключитесь на файл DSL."
            if is_ru
            else "Current code is not SCLT DSL (C++ or another target language detected). "
            "Decompile to DSL or open a DSL file to run simulation."
        )
        return False, msg, 1

    ok_br, err_br, line_br = _check_brackets_balance(source_code, is_ru)
    if not ok_br:
        return False, err_br, line_br

    return True, "", None


__all__ = [
    "is_valid_dsl_code",
    "validate_dsl_before_sim",
]