"""Inspector subpackage — API через ленивый __getattr__ (PEP 562)."""
from __future__ import annotations

from .cpp_lexer import (
    AI_TASK_RE,
    CPP_KEYWORDS,
    DSL_MARKER_RE,
    TOKEN_RE,
    AITaskInfo,
    FuncDecl,
    InnovationEntry,
    InnovationsReport,
    Issue,
    Token,
    attach_memory_rules,
    extract_ai_tasks,
    extract_declared_vars,
    extract_includes,
    extract_skeleton_segments,
    extract_struct_fields,
    extract_top_level_statements,
    is_subsequence_of_segments,
    normalize_lang,
    parse_declarations,
    strip_trivial_stubs,
    tokenize_cpp,
)

__all__ = [
    "CPP_KEYWORDS", "TOKEN_RE", "AI_TASK_RE", "DSL_MARKER_RE", "normalize_lang",
    "Token", "tokenize_cpp", "FuncDecl", "AITaskInfo", "Issue",
    "InnovationEntry", "InnovationsReport", "extract_includes", "extract_ai_tasks",
    "extract_declared_vars", "extract_struct_fields", "extract_top_level_statements",
    "parse_declarations", "attach_memory_rules", "extract_skeleton_segments",
    "is_subsequence_of_segments", "strip_trivial_stubs",
    "SCLTInspector", "format_report",
]


def __getattr__(name: str):
    if name == "SCLTInspector":
        from .validator_cpp import SCLTInspector
        globals()["SCLTInspector"] = SCLTInspector
        return SCLTInspector
    if name == "format_report":
        from .report import format_report
        globals()["format_report"] = format_report
        return format_report
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")