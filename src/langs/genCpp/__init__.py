"""Пакет языка genCpp (SCLT DSL → C++).

Публичное API (SCLTInspector, format_report, msg, normalize_lang) — через
ленивый __getattr__ (PEP 562). Обычный импорт подпакетов (highlighter, log,
inspector.*) не тянет за собой ничего лишнего.
"""
from __future__ import annotations

__all__ = ["SCLTInspector", "format_report", "msg", "normalize_lang"]


def __getattr__(name: str):
    if name == "SCLTInspector":
        from .inspector.validator_cpp import SCLTInspector
        globals()["SCLTInspector"] = SCLTInspector
        return SCLTInspector
    if name == "format_report":
        from .inspector.report import format_report
        globals()["format_report"] = format_report
        return format_report
    if name == "msg":
        from .log import msg
        globals()["msg"] = msg
        return msg
    if name == "normalize_lang":
        from .log import normalize_lang
        globals()["normalize_lang"] = normalize_lang
        return normalize_lang
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")