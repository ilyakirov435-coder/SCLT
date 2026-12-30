from __future__ import annotations

from typing import TYPE_CHECKING, List, Optional

try:
    from langs.genCpp.lang.inspector.cpp_lexer import InnovationsReport, normalize_lang
except ImportError:
    from cpp_lexer import InnovationsReport, normalize_lang  # type: ignore

if TYPE_CHECKING:
    try:
        from langs.genCpp.lang.inspector.validator_cpp import SCLTInspector
    except ImportError:
        from validator_cpp import SCLTInspector  # type: ignore


def format_report(
    inspector: SCLTInspector,
    score: int,
    level: str,
    new_funcs: Optional[List[str]] = None,
    lang: Optional[str] = None,
) -> str:
    eff_lang = normalize_lang(lang if lang is not None else getattr(inspector, "lang", "eng"))
    inn = getattr(inspector, "innovations", InnovationsReport())

    lines: List[str] = []
    lines.append("=" * 72)
    if eff_lang == "ru":
        lines.append(f"ОТЧЕТ АНАЛИЗАТОРА SCLT | ВЫПОЛНЕННОСТЬ ЗАДАЧИ: {score}/100 ({level})")
    else:
        lines.append(f"SCLT INSPECTOR REPORT | TASK COMPLETION: {score}/100 ({level})")
    lines.append("=" * 72)

    if inspector.issues:
        for iss in inspector.issues:
            loc_str = (
                f" (строка {iss.line})"
                if (eff_lang == "ru" and iss.line)
                else (f" (line {iss.line})" if iss.line else "")
            )
            lines.append(f"[- {iss.penalty}]:")
            lines.append(f"    [{iss.category}]{loc_str} {iss.message}")
        lines.append("-" * 72)

    if inn.has_any():
        if eff_lang == "ru":
            lines.append("[ИНФО]:")
            for entry in sorted(inn.entries, key=lambda e: e.line):
                lines.append(f"    {entry.line} строка - ({entry.tag}) {entry.snippet}")
        else:
            lines.append("[INFO]:")
            for entry in sorted(inn.entries, key=lambda e: e.line):
                lines.append(f"    line {entry.line} - ({entry.tag}) {entry.snippet}")
        lines.append("-" * 72)

    if not inspector.issues:
        if eff_lang == "ru":
            lines.append("[ОК] Все задачи выполнены, нарушения контракта и памяти отсутствуют.")
        else:
            lines.append("[OK] All tasks completed; no contract, memory, or rule violations.")
    else:
        has_critical = any(iss.severity == "CRITICAL" for iss in inspector.issues)
        if eff_lang == "ru":
            if has_critical:
                lines.append("[СБОЙ] Обнаружены критические нарушения контракта или памяти.")
            else:
                lines.append("[ВНИМАНИЕ] Задачи выполнены, но обнаружены отклонения от каркаса.")
        else:
            if has_critical:
                lines.append("[FAIL] Critical contract or memory violations detected.")
            else:
                lines.append("[WARN] Tasks completed, but deviations from skeleton were detected.")

    lines.append("=" * 72)
    return "\n".join(lines)