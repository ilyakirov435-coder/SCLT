from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Set

from ....log import msg, normalize_lang


def resolve_program_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    here = Path(__file__).resolve().parent
    if here.name == "simulation" and here.parent.name == "parser":
        return here.parent.parent.parent.parent.parent
    if here.name == "parser" and here.parent.name == "lang":
        return here.parent.parent.parent.parent
    if here.name == "lang" and here.parent.parent.name == "langs":
        return here.parent.parent.parent
    if here.parent.name == "langs":
        return here.parent.parent
    return here


PROGRAM_DIR = resolve_program_dir()
if str(PROGRAM_DIR) not in sys.path:
    sys.path.insert(0, str(PROGRAM_DIR))


KEYWORDS_AND_BUILTINS: Set[str] = {
    "if", "elif", "else", "for", "while", "in", "range", "return", "break", "continue",
    "func", "trigger", "abstract", "condition", "arg", "print", "input",
    "alloc", "ALLOC", "free", "FREE", "take", "stack", "const", "file",
    "import", "from", "true", "false", "and", "or", "not",
    "Vec2", "Vec3", "int", "float", "double", "bool", "string", "str", "len", "abs", "min", "max", "sqrt",
}


class SimulationError(Exception):
    """Ошибка времени выполнения при симуляции SCLT DSL."""

    def __init__(self, message: str, line: int = 0) -> None:
        super().__init__(message)
        self.line = line


class SimulationStopped(Exception):
    """Остановка симуляции по запросу пользователя."""


class ReturnSignal(Exception):
    def __init__(self, value: Any = None) -> None:
        self.value = value


class BreakSignal(Exception):
    pass


class ContinueSignal(Exception):
    pass


@dataclass
class SimVec2:
    x: float = 0.0
    y: float = 0.0

    def __repr__(self) -> str:
        return f"Vec2({self._fmt(self.x)}, {self._fmt(self.y)})"

    @staticmethod
    def _fmt(v: float) -> str:
        return str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)


@dataclass
class SimVec3:
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0

    def __repr__(self) -> str:
        return f"Vec3({SimVec2._fmt(self.x)}, {SimVec2._fmt(self.y)}, {SimVec2._fmt(self.z)})"


@dataclass
class SimHeapResource:
    kind: str  # "value" | "array" | "obj" | "file"
    value: Any
    alloc_line: int
    freed: bool = False
    moved_to: Optional[str] = None


@dataclass
class SimParam:
    name: str
    take: bool = False


@dataclass
class SimFuncDef:
    name: str
    params: List[SimParam]
    body_lines: List[tuple[int, str]]
    decorators: List[tuple[str, List[str], int]] = field(default_factory=list)


@dataclass
class SimTriggerDef:
    name: str
    params: List[SimParam]
    body_lines: List[tuple[int, str]]


@dataclass
class SimAbstractAction:
    name: str
    params: List[SimParam]
    body_lines: List[tuple[int, str]]


@dataclass
class SimAbstractDef:
    name: str
    params: List[SimParam]
    condition_parts: List[str]
    actions: Dict[str, SimAbstractAction]


@dataclass
class SimScope:
    vars: Dict[str, Any] = field(default_factory=dict)
    consts: Set[str] = field(default_factory=set)
    stacks: Set[str] = field(default_factory=set)
    heap: Dict[str, SimHeapResource] = field(default_factory=dict)
    parent: Optional["SimScope"] = None

    def resolve_scope(self, name: str) -> Optional["SimScope"]:
        cur: Optional[SimScope] = self
        while cur is not None:
            if name in cur.vars or name in cur.heap:
                return cur
            cur = cur.parent
        return None

    def get_var(self, name: str, line: int, lang: str) -> Any:
        owner = self.resolve_scope(name)
        if owner is None:
            raise SimulationError(msg(lang, "sim_undef_var", line=line, name=name), line=line)
        if name in owner.heap:
            res = owner.heap[name]
            if res.freed:
                raise SimulationError(msg(lang, "uaf", line=line, name=name), line=line)
            if res.moved_to is not None:
                raise SimulationError(msg(lang, "uam", line=line, name=name, moved_to=res.moved_to), line=line)
            return res.value
        return owner.vars[name]

    def set_var(self, name: str, value: Any, line: int, lang: str) -> None:
        owner = self.resolve_scope(name)
        if owner is not None:
            if name in owner.consts:
                raise SimulationError(msg(lang, "const_reassign", line=line, name=name), line=line)
            if name in owner.heap:
                res = owner.heap[name]
                if res.freed:
                    raise SimulationError(msg(lang, "uaf", line=line, name=name), line=line)
                if res.moved_to is not None:
                    raise SimulationError(msg(lang, "uam", line=line, name=name, moved_to=res.moved_to), line=line)
                res.value = value
                owner.vars[name] = value
                return
            owner.vars[name] = value
        else:
            self.vars[name] = value


def sanitize_ident(raw: str) -> str:
    return raw.strip().replace("-", "_")


def split_inline_comment(line: str) -> str:
    in_str: Optional[str] = None
    escaped = False
    n = len(line)
    i = 0
    while i < n:
        ch = line[i]
        if escaped:
            escaped = False
            i += 1
            continue
        if ch == "\\" and in_str is not None:
            escaped = True
            i += 1
            continue
        if in_str is not None:
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in ('"', "'"):
            in_str = ch
            i += 1
            continue
        if ch == "#":
            return line[:i]
        if ch == "/" and i + 1 < n and line[i + 1] == "/":
            return line[:i]
        i += 1
    return line


def split_top_level_args(text: str) -> List[str]:
    args: List[str] = []
    buf: List[str] = []
    depth_p = depth_b = depth_c = 0
    in_str: Optional[str] = None
    escaped = False

    for ch in text:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if ch == "\\" and in_str is not None:
            buf.append(ch)
            escaped = True
            continue
        if in_str is not None:
            buf.append(ch)
            if ch == in_str:
                in_str = None
            continue
        if ch in ('"', "'"):
            in_str = ch
            buf.append(ch)
            continue
        if ch == "(":
            depth_p += 1
        elif ch == ")":
            depth_p = max(0, depth_p - 1)
        elif ch == "[":
            depth_b += 1
        elif ch == "]":
            depth_b = max(0, depth_b - 1)
        elif ch == "{":
            depth_c += 1
        elif ch == "}":
            depth_c = max(0, depth_c - 1)

        if ch == "," and depth_p == 0 and depth_b == 0 and depth_c == 0:
            part = "".join(buf).strip()
            if part:
                args.append(part)
            buf = []
        else:
            buf.append(ch)

    tail = "".join(buf).strip()
    if tail:
        args.append(tail)
    return args


def is_ai_prompt_paren(expr: str) -> bool:
    s = expr.strip()
    if not (s.startswith("(") and s.endswith(")")):
        return False
    depth = 0
    in_str: Optional[str] = None
    escaped = False
    for i, ch in enumerate(s):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_str is not None:
            escaped = True
            continue
        if in_str is not None:
            if ch == in_str:
                in_str = None
            continue
        if ch in ('"', "'"):
            in_str = ch
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0 and i < len(s) - 1:
                return False
    if depth != 0:
        return False

    inner = s[1:-1].strip()
    if not inner:
        return False
    parts = split_top_level_args(inner)
    if len(parts) >= 2:
        return True
    p0 = parts[0].strip()
    return (p0.startswith('"') and p0.endswith('"')) or (p0.startswith("'") and p0.endswith("'"))


def parse_sim_params(raw_params: str, line_num: int, lang: str) -> List[SimParam]:
    if not raw_params.strip():
        return []
    result: List[SimParam] = []
    for item in split_top_level_args(raw_params):
        tokens = item.strip().split()
        if len(tokens) == 1:
            result.append(SimParam(name=sanitize_ident(tokens[0]), take=False))
        elif len(tokens) == 2 and tokens[0] == "take":
            result.append(SimParam(name=sanitize_ident(tokens[1]), take=True))
        else:
            raise SimulationError(msg(lang, "bad_param", p=item, line=line_num), line=line_num)
    return result


def coerce_input_value(raw_input: str, existing_val: Any = None) -> Any:
    text = raw_input.strip()
    if isinstance(existing_val, bool):
        low = text.lower()
        if low in ("1", "true", "yes", "y", "да", "д"):
            return True
        if low in ("0", "false", "no", "n", "нет", "н"):
            return False
    if isinstance(existing_val, int) and not isinstance(existing_val, bool):
        try:
            return int(text, 0)
        except ValueError:
            pass
    if isinstance(existing_val, float):
        try:
            return float(text)
        except ValueError:
            pass

    if re.match(r"^-?\d+$", text):
        try:
            return int(text)
        except ValueError:
            return text
    if re.match(r"^-?\d+\.\d+$", text):
        try:
            return float(text)
        except ValueError:
            return text
    return raw_input


def format_runtime_value(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if val is None:
        return "null"
    if isinstance(val, list):
        return "[" + ", ".join(format_runtime_value(x) for x in val) + "]"
    return str(val)


__all__ = [
    "PROGRAM_DIR",
    "KEYWORDS_AND_BUILTINS",
    "SimulationError",
    "SimulationStopped",
    "ReturnSignal",
    "BreakSignal",
    "ContinueSignal",
    "SimVec2",
    "SimVec3",
    "SimHeapResource",
    "SimParam",
    "SimFuncDef",
    "SimTriggerDef",
    "SimAbstractAction",
    "SimAbstractDef",
    "SimScope",
    "sanitize_ident",
    "split_inline_comment",
    "split_top_level_args",
    "is_ai_prompt_paren",
    "parse_sim_params",
    "coerce_input_value",
    "format_runtime_value",
    "msg",
    "normalize_lang",
]
