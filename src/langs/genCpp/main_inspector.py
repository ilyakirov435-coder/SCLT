from __future__ import annotations

import sys
from pathlib import Path


def _resolve_program_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    here = Path(__file__).resolve().parent
    if here.parent.name == "langs":
        return here.parent.parent
    return here


PROGRAM_DIR = _resolve_program_dir()
if str(PROGRAM_DIR) not in sys.path:
    sys.path.insert(0, str(PROGRAM_DIR))

try:
    from langs.genCpp.lang.inspector.cpp_lexer import (
        CPP_KEYWORDS,
        DSL_MARKER_RE,
        AI_TASK_RE,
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
    from langs.genCpp.lang.inspector.report import format_report
    from langs.genCpp.lang.inspector.validator_cpp import SCLTInspector
except ImportError:
    from lang.inspector.cpp_lexer import (  # type: ignore
        CPP_KEYWORDS,
        DSL_MARKER_RE,
        AI_TASK_RE,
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
    from lang.inspector.report import format_report  # type: ignore
    from lang.inspector.validator_cpp import SCLTInspector  # type: ignore


def main() -> None:
    if len(sys.argv) < 3:
        print("Usage: python main_inspector.py <input.cpp> <output.cpp> [eng|ru]")
        sys.exit(1)

    lang = sys.argv[3] if len(sys.argv) > 3 else "eng"

    with open(sys.argv[1], "r", encoding="utf-8") as f:
        in_code = f.read()
    with open(sys.argv[2], "r", encoding="utf-8") as f:
        out_code = f.read()

    inspector = SCLTInspector(in_code, out_code, lang=lang)
    score, level = inspector.run_all_checks()

    print(format_report(inspector, score, level, lang=lang))
    sys.exit(0 if level not in ("НИЗКИЙ", "LOW") else 2)


__all__ = [
    "CPP_KEYWORDS",
    "TOKEN_RE",
    "AI_TASK_RE",
    "DSL_MARKER_RE",
    "normalize_lang",
    "Token",
    "tokenize_cpp",
    "FuncDecl",
    "AITaskInfo",
    "Issue",
    "InnovationEntry",
    "InnovationsReport",
    "extract_includes",
    "extract_ai_tasks",
    "extract_declared_vars",
    "extract_struct_fields",
    "extract_top_level_statements",
    "parse_declarations",
    "attach_memory_rules",
    "extract_skeleton_segments",
    "is_subsequence_of_segments",
    "strip_trivial_stubs",
    "SCLTInspector",
    "format_report",
    "main",
]


if __name__ == "__main__":
    main()
