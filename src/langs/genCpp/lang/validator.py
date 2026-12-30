from __future__ import annotations

import copy
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


def _resolve_program_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    here = Path(__file__).resolve().parent
    if here.name == "lang" and here.parent.parent.name == "langs":
        return here.parent.parent.parent
    if here.parent.name == "langs":
        return here.parent.parent
    return here


PROGRAM_DIR = _resolve_program_dir()
if str(PROGRAM_DIR) not in sys.path:
    sys.path.insert(0, str(PROGRAM_DIR))

try:
    from langs.genCpp.log import MESSAGES, msg, normalize_lang, register_messages
except ImportError:
    MESSAGES: Dict[str, Dict[str, str]] = {}

    def normalize_lang(lang: Optional[str]) -> str:
        if not lang:
            return "eng"
        val = lang.strip().lower()
        return "ru" if val in ("ru", "rus", "russian") else "eng"

    def register_messages(extra: Dict[str, Dict[str, str]]) -> None:
        for lng, table in extra.items():
            MESSAGES.setdefault(lng, {}).update(table)

    def msg(lang: str, key: str, **kwargs: Any) -> str:
        norm = normalize_lang(lang)
        tmpl = MESSAGES.get(norm, {}).get(key) or MESSAGES.get("eng", {}).get(key) or key
        return tmpl.format(**kwargs) if kwargs else tmpl


register_messages(
    {
        "eng": {
            "bad_abstract": "Line {line}: invalid 'abstract' declaration: {header}",
            "bad_trigger": "Line {line}: invalid 'trigger' declaration: {header}",
            "bad_func": "Line {line}: invalid 'func' declaration: {header}",
            "nested_abstract": "Line {line}: nested 'abstract' blocks are not allowed",
            "nested_trigger": "Line {line}: nested 'trigger' blocks are not allowed",
            "nested_func": "Line {line}: nested 'func' blocks are not allowed",
            "decorator_outside_func": "Line {line}: decorator '@...' can only be used inside 'func'",
            "trigger_not_found": "Line {line}: unknown trigger or block '{name}' (declare 'trigger {name}(...):' first)",
            "abstract_not_found": "Line {line}: abstract template '{name}' is not defined",
            "abstract_args_mismatch": "Line {line}: abstract '{name}' expects {expected} arguments, got {got}",
            "return_only_func": "Line {line}: 'return' is only allowed inside 'func' or 'trigger'",
            "scope_trigger": "trigger '{name}'",
        },
        "ru": {
            "bad_abstract": "Строка {line}: некорректное объявление 'abstract': {header}",
            "bad_trigger": "Строка {line}: некорректное объявление 'trigger': {header}",
            "bad_func": "Строка {line}: некорректное объявление 'func': {header}",
            "nested_abstract": "Строка {line}: вложенные блоки 'abstract' запрещены",
            "nested_trigger": "Строка {line}: вложенные блоки 'trigger' запрещены",
            "nested_func": "Строка {line}: вложенные блоки 'func' запрещены",
            "decorator_outside_func": "Строка {line}: декоратор '@...' можно использовать только внутри 'func'",
            "trigger_not_found": "Строка {line}: неизвестный триггер или блок '{name}' (сначала объявите 'trigger {name}(...):')",
            "abstract_not_found": "Строка {line}: абстрактный шаблон '{name}' не найден",
            "abstract_args_mismatch": "Строка {line}: шаблон '{name}' ожидает {expected} аргументов, передано {got}",
            "return_only_func": "Строка {line}: 'return' разрешён только внутри 'func' или 'trigger'",
            "scope_trigger": "триггер '{name}'",
        },
    }
)


KEYWORDS_AND_BUILTINS = {
    "abstract",
    "func",
    "trigger",
    "condition",
    "arg",
    "return",
    "if",
    "elif",
    "else",
    "while",
    "for",
    "in",
    "range",
    "break",
    "continue",
    "and",
    "or",
    "not",
    "true",
    "false",
    "import",
    "from",
    "alloc",
    "free",
    "stack",
    "const",
    "take",
    "print",
    "input",
    "Vec2",
    "Vec3",
    "file",
    "read_file",
    "read_lines",
    "write_file",
    "append_file",
    "file_exists",
    "find_files",
    "contains",
    "read_line",
    "write",
}


@dataclass
class ParamDef:
    name: str
    take: bool = False


@dataclass
class AbstractActionDef:
    raw_name: str
    ident_name: str
    params: List[ParamDef]
    raw_body_lines: List[str] = field(default_factory=list)
    compiled_body_lines: List[str] = field(default_factory=list)


@dataclass
class AbstractTemplate:
    raw_name: str
    ident_name: str
    params: List[ParamDef]
    condition_raw: str = ""
    condition_parts: List[str] = field(default_factory=list)
    actions: Dict[str, AbstractActionDef] = field(default_factory=dict)
    leading_comments: List[str] = field(default_factory=list)
    header_comment: str = ""
    imported: bool = False


@dataclass
class TriggerDef:
    raw_name: str
    ident_name: str
    params: List[ParamDef]
    body_lines: List[str] = field(default_factory=list)
    leading_comments: List[str] = field(default_factory=list)
    header_comment: str = ""
    imported: bool = False


@dataclass
class TriggerHandler:
    trigger_raw_name: str
    trigger_ident_name: str
    args_formatted: List[str]
    body_lines: List[str]
    leading_comments: List[str] = field(default_factory=list)
    header_comment: str = ""


@dataclass
class DecoratorBind:
    template_name: str
    args_raw: List[str]
    line_num: int


@dataclass
class UserFuncDef:
    raw_name: str
    ident_name: str
    params: List[ParamDef]
    has_return: bool
    body: List[str]
    decorators: List[DecoratorBind] = field(default_factory=list)
    local_values: Dict[str, str] = field(default_factory=dict)
    leading_comments: List[str] = field(default_factory=list)
    header_comment: str = ""
    inherit_meta: str = ""
    imported: bool = False


@dataclass
class MemRecord:
    status: str  # "ALIVE", "FREED", "MOVED"
    is_array: bool
    line: int
    elem_type: str
    moved_to: str = ""


class MemoryTracker:
    def __init__(self, lang: str = "eng") -> None:
        self.lang: str = normalize_lang(lang)
        self.vars: Dict[str, MemRecord] = {}

    def clone(self) -> "MemoryTracker":
        new_tracker = MemoryTracker(lang=self.lang)
        new_tracker.vars = copy.deepcopy(self.vars)
        return new_tracker

    def alloc(self, name: str, is_array: bool, elem_type: str, line: int) -> None:
        if name in self.vars and self.vars[name].status == "ALIVE":
            raise SyntaxError(msg(self.lang, "alloc_exists", line=line, name=name))
        self.vars[name] = MemRecord(
            status="ALIVE",
            is_array=is_array,
            line=line,
            elem_type=elem_type,
        )

    def check_readable(self, name: str, line: int) -> None:
        if name not in self.vars:
            return
        rec = self.vars[name]
        if rec.status == "FREED":
            raise SyntaxError(msg(self.lang, "uaf", line=line, name=name))
        if rec.status == "MOVED":
            raise SyntaxError(msg(self.lang, "uam", line=line, name=name, moved_to=rec.moved_to))

    def move_to(self, name: str, target_fn: str, line: int) -> None:
        if name not in self.vars:
            raise SyntaxError(msg(self.lang, "move_unalloc", line=line, name=name, target_fn=target_fn))
        rec = self.vars[name]
        if rec.status == "FREED":
            raise SyntaxError(msg(self.lang, "move_freed", line=line, name=name, target_fn=target_fn))
        if rec.status == "MOVED":
            raise SyntaxError(
                msg(self.lang, "move_again", line=line, name=name, target_fn=target_fn, moved_to=rec.moved_to)
            )
        rec.status = "MOVED"
        rec.moved_to = target_fn

    def free(self, name: str, line: int) -> Tuple[bool, str]:
        if name not in self.vars:
            raise SyntaxError(msg(self.lang, "free_unalloc", line=line, name=name))
        rec = self.vars[name]
        if rec.status == "FREED":
            raise SyntaxError(msg(self.lang, "double_free", line=line, name=name))
        if rec.status == "MOVED":
            raise SyntaxError(msg(self.lang, "free_moved", line=line, name=name, moved_to=rec.moved_to))
        rec.status = "FREED"
        return rec.is_array, rec.elem_type

    def verify_all_freed(self, scope_label: str) -> None:
        leaks = [
            msg(self.lang, "leak_item", k=k, line=v.line)
            for k, v in self.vars.items()
            if v.status == "ALIVE"
        ]
        if leaks:
            raise SyntaxError(
                msg(self.lang, "leak_end", scope_label=scope_label, leaks=", ".join(leaks))
            )

    @staticmethod
    def verify_loop_invariance(
        before: "MemoryTracker", after: "MemoryTracker", line: int
    ) -> "MemoryTracker":
        lang = before.lang
        for key, rec_after in after.vars.items():
            if key not in before.vars:
                if rec_after.status == "ALIVE":
                    raise SyntaxError(msg(lang, "loop_leak", line=line, key=key))
            else:
                rec_before = before.vars[key]
                if rec_before.status != rec_after.status:
                    raise SyntaxError(
                        msg(
                            lang,
                            "loop_state",
                            line=line,
                            key=key,
                            before=rec_before.status,
                            after=rec_after.status,
                        )
                    )
        return before.clone()

    @staticmethod
    def merge_branches(
        branch_a: "MemoryTracker", branch_b: "MemoryTracker", line: int
    ) -> "MemoryTracker":
        lang = branch_a.lang
        all_keys = set(branch_a.vars.keys()) | set(branch_b.vars.keys())
        merged = MemoryTracker(lang=lang)

        for key in all_keys:
            in_a = key in branch_a.vars
            in_b = key in branch_b.vars

            if in_a != in_b:
                raise SyntaxError(msg(lang, "branch_missing", line=line, key=key))

            rec_a = branch_a.vars[key]
            rec_b = branch_b.vars[key]

            if rec_a.status != rec_b.status:
                raise SyntaxError(
                    msg(
                        lang,
                        "branch_state",
                        line=line,
                        key=key,
                        if_st=rec_a.status,
                        else_st=rec_b.status,
                    )
                )

            merged.vars[key] = copy.deepcopy(rec_a)

        return merged


def sanitize_ident(name: str) -> str:
    return name.strip().replace("-", "_")


def split_inline_comment(line: str) -> Tuple[str, str]:
    in_str = False
    str_char = ""
    i = 0
    while i < len(line):
        ch = line[i]
        if in_str:
            if ch == "\\" and i + 1 < len(line):
                i += 2
                continue
            if ch == str_char:
                in_str = False
        else:
            if ch in ('"', "'"):
                in_str = True
                str_char = ch
            elif ch == "/" and i + 1 < len(line) and line[i + 1] == "/":
                return line[:i].rstrip(), line[i:].rstrip()
            elif ch == "#":
                rest = line[i + 1 :].lstrip()
                return line[:i].rstrip(), f"// {rest}" if rest else "//"
        i += 1
    return line, ""


def append_comment(code_line: str, comment: str) -> str:
    if not comment:
        return code_line
    return f"{code_line} {comment}"


def replace_logical_operators(expr: str) -> str:
    out: List[str] = []
    i = 0
    n = len(expr)
    while i < n:
        ch = expr[i]
        if ch in ('"', "'"):
            quote = ch
            start = i
            i += 1
            while i < n:
                if expr[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if expr[i] == quote:
                    i += 1
                    break
                i += 1
            out.append(expr[start:i])
            continue

        if ch.isalpha() or ch == "_":
            start = i
            while i < n and (expr[i].isalnum() or expr[i] in ("_", "-")):
                i += 1
            word = expr[start:i]
            if word == "and":
                out.append("&&")
            elif word == "or":
                out.append("||")
            elif word == "not":
                out.append("!")
            else:
                out.append(sanitize_ident(word))
            continue

        out.append(ch)
        i += 1
    return "".join(out)


def split_top_level_args(args_str: str) -> List[str]:
    parts: List[str] = []
    current: List[str] = []
    depth = 0
    in_str = False
    str_char = ""
    i = 0
    while i < len(args_str):
        ch = args_str[i]
        if in_str:
            current.append(ch)
            if ch == "\\" and i + 1 < len(args_str):
                current.append(args_str[i + 1])
                i += 2
                continue
            if ch == str_char:
                in_str = False
        else:
            if ch in ('"', "'"):
                in_str = True
                str_char = ch
                current.append(ch)
            elif ch in ("(", "[", "{"):
                depth += 1
                current.append(ch)
            elif ch in (")", "]", "}"):
                depth -= 1
                current.append(ch)
            elif ch == "," and depth == 0:
                parts.append("".join(current).strip())
                current = []
            else:
                current.append(ch)
        i += 1
    if current:
        val = "".join(current).strip()
        if val:
            parts.append(val)
    return parts


def parse_param_list(params_raw: str, line_num: int, lang: str = "eng") -> List[ParamDef]:
    params: List[ParamDef] = []
    for raw_p in params_raw.split(","):
        p = raw_p.strip()
        if not p:
            continue
        take_m = re.match(r"^take\s+([A-Za-z_][A-Za-z0-9_-]*)$", p)
        if take_m:
            params.append(ParamDef(name=sanitize_ident(take_m.group(1)), take=True))
        elif re.match(r"^[A-Za-z_][A-Za-z0-9_-]*$", p):
            params.append(ParamDef(name=sanitize_ident(p), take=False))
        else:
            raise SyntaxError(msg(lang, "bad_param", p=p, line=line_num))
    return params


def unify_element_types(types: List[str]) -> str:
    clean = [t for t in types if t and t != "auto"]
    if not clean:
        return "auto"
    unique = set(clean)
    if len(unique) == 1:
        return next(iter(unique))
    if unique <= {"int", "double"}:
        return "double"
    return "auto"


def is_ai_prompt_paren(expr: str) -> bool:
    s = expr.strip()
    if not (s.startswith("(") and s.endswith(")")):
        return False
    depth = 0
    for i, ch in enumerate(s):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0 and i < len(s) - 1:
                return False
    inner = s[1:-1].strip()
    if not inner:
        return False
    parts = split_top_level_args(inner)
    if len(parts) > 1:
        return True
    single = parts[0].strip()
    return (single.startswith('"') and single.endswith('"')) or (
        single.startswith("'") and single.endswith("'")
    )
