from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

CPP_KEYWORDS = {
    "alignas", "alignof", "and", "and_eq", "asm", "atomic_cancel", "atomic_commit",
    "atomic_noexcept", "auto", "bitand", "bitor", "bool", "break", "case", "catch",
    "char", "char8_t", "char16_t", "char32_t", "class", "compl", "concept", "const",
    "consteval", "constexpr", "constinit", "const_cast", "continue", "co_await",
    "co_return", "co_yield", "decltype", "default", "delete", "do", "double",
    "dynamic_cast", "else", "enum", "explicit", "export", "extern", "false", "float",
    "for", "friend", "goto", "if", "inline", "int", "long", "mutable", "namespace",
    "new", "noexcept", "not", "not_eq", "nullptr", "operator", "or", "or_eq",
    "private", "protected", "public", "reflexpr", "register", "reinterpret_cast",
    "requires", "return", "short", "signed", "sizeof", "static", "static_assert",
    "static_cast", "struct", "switch", "synchronized", "template", "this",
    "thread_local", "throw", "true", "try", "typedef", "typeid", "typename",
    "union", "unsigned", "using", "virtual", "void", "volatile", "wchar_t",
    "while", "xor", "xor_eq",
}

TOKEN_RE = re.compile(
    r"""
    (?P<PREPROC>^[ \t]*\#[^\n]*)
  | (?P<COMMENT>//[^\n]*|/\*[\s\S]*?\*/)
  | (?P<STRING>R"(?P<RAW_DELIM>[^(]*)\([\s\S]*?\)(?P=RAW_DELIM)"|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')
  | (?P<NUMBER>\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?[uUlLfF]*\b)
  | (?P<IDENT>\b[A-Za-z_][A-Za-z0-9_]*\b)
  | (?P<OP><<=|>>=|->\*|::|\.\.\.|<<|>>|<=|>=|==|!=|&&|\|\||\+\+|--|->|\+=|-=|\*=|/=|%=|&=|\|=|\^=|[{}()\[\];,?:.~!+\-*/%&|^=<>])
    """,
    re.MULTILINE | re.VERBOSE,
)

AI_TASK_RE = re.compile(
    r"//\s*\[AI_TASK:\s*(?:(AF|AC)\s+([A-Za-z0-9_-]+)\s*-\s*)?\[([^\]]+)\]\s*(.*?)\s*(?:<([A-Za-z0-9_-]*)>)?\s*\]\s*$"
)

# Характерные маркеры исходного DSL (если поданы вместо C++ каркаса)
DSL_MARKER_RE = re.compile(
    r"^\s*(?:ALLOC|TAKE|BORROW|FUNC|STRUCT|TASK|CONDITION|STEP|IMPL)\b",
    re.MULTILINE,
)


def normalize_lang(lang: str) -> str:
    val = (lang or "eng").strip().lower()
    if val in ("ru", "rus", "russian"):
        return "ru"
    return "eng"


@dataclass
class Token:
    kind: str
    value: str
    line: int


def tokenize_cpp(code: str) -> List[Token]:
    tokens: List[Token] = []
    line_num = 1
    last_pos = 0

    for m in TOKEN_RE.finditer(code):
        line_num += code.count("\n", last_pos, m.start())
        last_pos = m.end()
        kind = m.lastgroup or ""
        val = m.group(0)
        if kind == "COMMENT":
            line_num += val.count("\n")
            continue
        if kind == "IDENT" and val in CPP_KEYWORDS:
            kind = "KEYWORD"
        tokens.append(Token(kind=kind, value=val, line=line_num))

    return tokens


@dataclass
class FuncDecl:
    name: str
    header_tokens: List[str]
    body_tokens: List[Token]
    start_line: int
    end_line: int
    take_params: Set[str] = field(default_factory=set)
    borrow_params: Set[str] = field(default_factory=set)
    local_vars: Set[str] = field(default_factory=set)


@dataclass
class AITaskInfo:
    line: int
    raw_text: str
    kind: str
    abstract_name: str
    key: str
    description: str
    var_name: str
    func_name: Optional[str] = None


@dataclass
class Issue:
    severity: str
    category: str
    penalty: int
    message: str
    line: Optional[int] = None


@dataclass
class InnovationEntry:
    line: int
    tag: str
    snippet: str


@dataclass
class InnovationsReport:
    entries: List[InnovationEntry] = field(default_factory=list)

    def add(self, line: int, tag: str, snippet: str) -> None:
        self.entries.append(InnovationEntry(line=line, tag=tag, snippet=snippet.strip()))

    def has_any(self) -> bool:
        return bool(self.entries)


def extract_includes(code: str) -> Dict[str, int]:
    """Возвращает словарь {заголовок: номер_строки}."""
    includes: Dict[str, int] = {}
    for line_no, line in enumerate(code.splitlines(), start=1):
        m = re.match(r'^\s*#\s*include\s+([<"][^>"]+[>"])', line)
        if m:
            includes[m.group(1)] = line_no
    return includes


def extract_ai_tasks(code: str, funcs: Optional[Dict[str, FuncDecl]] = None) -> List[AITaskInfo]:
    tasks: List[AITaskInfo] = []
    for idx, line in enumerate(code.splitlines(), start=1):
        m_full = AI_TASK_RE.search(line)
        if m_full:
            raw_txt = line[m_full.start():].strip()
            kind = (m_full.group(1) or "").strip()
            abs_name = (m_full.group(2) or "").strip()
            key = (m_full.group(3) or "").strip()
            desc = (m_full.group(4) or "").strip()
            var_name = (m_full.group(5) or "").strip().replace("-", "_")
            owner_fn: Optional[str] = None
            if funcs:
                for fn in funcs.values():
                    if fn.start_line <= idx <= fn.end_line:
                        owner_fn = fn.name
                        break
            tasks.append(
                AITaskInfo(
                    line=idx,
                    raw_text=raw_txt,
                    kind=kind,
                    abstract_name=abs_name,
                    key=key,
                    description=desc,
                    var_name=var_name,
                    func_name=owner_fn,
                )
            )
            continue

        m_generic = re.search(r"//\s*\[AI_TASK:\s*(.+?)\]\s*$", line)
        if m_generic:
            raw_txt = line[m_generic.start():].strip()
            owner_fn = None
            if funcs:
                for fn in funcs.values():
                    if fn.start_line <= idx <= fn.end_line:
                        owner_fn = fn.name
                        break
            tasks.append(
                AITaskInfo(
                    line=idx,
                    raw_text=raw_txt,
                    kind="",
                    abstract_name="",
                    key="",
                    description=m_generic.group(1).strip(),
                    var_name="",
                    func_name=owner_fn,
                )
            )
    return tasks


def extract_declared_vars(tokens: List[Token]) -> Dict[str, int]:
    """Извлекает {имя_переменной: первая_строка_объявления} из списка токенов."""
    vars_found: Dict[str, int] = {}
    n = len(tokens)
    type_starters = {
        "int", "long", "short", "char", "float", "double", "bool", "void",
        "auto", "size_t", "uint8_t", "uint16_t", "uint32_t", "uint64_t",
        "int8_t", "int16_t", "int32_t", "int64_t", "string", "vector",
    }
    for i in range(n - 1):
        tok = tokens[i]
        next_tok = tokens[i + 1]
        if tok.kind == "IDENT" and next_tok.value in ("=", ";", ",", ")", "["):
            if i > 0:
                prev = tokens[i - 1]
                if prev.value in ("*", "&", ">", "::") or prev.value in type_starters or (
                    prev.kind == "IDENT" and prev.value not in ("return", "delete", "new", "throw", "case", "goto")
                ):
                    if tok.value not in vars_found:
                        vars_found[tok.value] = tok.line
    return vars_found


def extract_struct_fields(body_tokens: List[Token]) -> Dict[str, Tuple[List[str], int]]:
    """Извлекает поля структуры {имя_поля: ([токены_объявления], строка)}."""
    fields: Dict[str, Tuple[List[str], int]] = {}
    cur: List[Token] = []
    depth = 0
    for tok in body_tokens:
        if tok.value in ("{", "("):
            depth += 1
            cur.append(tok)
        elif tok.value in ("}", ")"):
            depth = max(0, depth - 1)
            cur.append(tok)
        elif tok.value == ";" and depth == 0:
            if cur:
                field_name = None
                field_line = cur[0].line
                for idx in range(len(cur) - 1, -1, -1):
                    if cur[idx].kind == "IDENT":
                        if idx + 1 == len(cur) or cur[idx + 1].value in ("=", "["):
                            field_name = cur[idx].value
                            field_line = cur[idx].line
                            break
                if field_name:
                    fields[field_name] = ([t.value for t in cur], field_line)
            cur = []
        else:
            cur.append(tok)
    return fields


def extract_top_level_statements(tokens: List[Token]) -> List[Tuple[int, List[str]]]:
    """
    Извлекает все инструкции на глобальном (вне функций и структур) уровне:
    [(строка_начала, [токены_инструкции]), ...]
    """
    stmts: List[Tuple[int, List[str]]] = []
    n = len(tokens)
    i = 0

    while i < n:
        tok = tokens[i]
        if tok.kind == "PREPROC":
            i += 1
            continue

        # Пропускаем template<...> заголовок перед struct/class/функцией
        if tok.value == "template" and i + 1 < n and tokens[i + 1].value == "<":
            t_depth = 1
            j = i + 2
            while j < n and t_depth > 0:
                if tokens[j].value == "<":
                    t_depth += 1
                elif tokens[j].value == ">":
                    t_depth -= 1
                j += 1
            i = j
            continue

        # Пропускаем объявления struct / class
        if tok.value in ("struct", "class") and i + 1 < n and tokens[i + 1].kind == "IDENT":
            j = i + 2
            while j < n and tokens[j].value not in ("{", ";"):
                j += 1
            if j < n and tokens[j].value == "{":
                depth = 1
                k = j + 1
                while k < n and depth > 0:
                    if tokens[k].value == "{":
                        depth += 1
                    elif tokens[k].value == "}":
                        depth -= 1
                    k += 1
                while k < n and tokens[k].value == ";":
                    k += 1
                i = k
                continue

        # Проверяем, не является ли это определением функции: IDENT (...) [const/noexcept] { ... }
        is_func_def = False
        if tok.kind in ("IDENT", "KEYWORD"):
            scan = i
            while scan < n and tokens[scan].value not in (";", "{", "}"):
                if tokens[scan].value == "(" and scan > i and tokens[scan - 1].kind == "IDENT":
                    p_depth = 1
                    p_idx = scan + 1
                    while p_idx < n and p_depth > 0:
                        if tokens[p_idx].value == "(":
                            p_depth += 1
                        elif tokens[p_idx].value == ")":
                            p_depth -= 1
                        p_idx += 1
                    while p_idx < n and tokens[p_idx].value in ("const", "noexcept", "override", "final"):
                        p_idx += 1
                    if p_idx < n and tokens[p_idx].value == "{":
                        is_func_def = True
                        b_depth = 1
                        m_idx = p_idx + 1
                        while m_idx < n and b_depth > 0:
                            if tokens[m_idx].value == "{":
                                b_depth += 1
                            elif tokens[m_idx].value == "}":
                                b_depth -= 1
                            m_idx += 1
                        i = m_idx
                        break
                scan += 1
        if is_func_def:
            continue

        # Любая другая глобальная инструкция (глобальные переменные, присваивания, вызовы и т.д.)
        stmt_start_line = tok.line
        stmt_vals: List[str] = []
        depth = 0
        while i < n:
            t_cur = tokens[i]
            if t_cur.kind == "PREPROC":
                break
            if t_cur.value == "{":
                depth += 1
            elif t_cur.value == "}":
                depth = max(0, depth - 1)
            stmt_vals.append(t_cur.value)
            i += 1
            if t_cur.value == ";" and depth == 0:
                break

        if stmt_vals:
            stmts.append((stmt_start_line, stmt_vals))

    return stmts


def parse_declarations(
    tokens: List[Token],
    dup_funcs: Optional[List[Tuple[str, int]]] = None,
    dup_structs: Optional[List[Tuple[str, int]]] = None,
) -> Tuple[Dict[str, FuncDecl], Dict[str, Tuple[List[Token], int]]]:
    funcs: Dict[str, FuncDecl] = {}
    structs: Dict[str, Tuple[List[Token], int]] = {}
    n = len(tokens)
    i = 0

    while i < n:
        tok = tokens[i]

        if tok.value in ("struct", "class") and i + 1 < n and tokens[i + 1].kind == "IDENT":
            s_name = tokens[i + 1].value
            s_line = tok.line
            j = i + 2
            while j < n and tokens[j].value not in ("{", ";"):
                j += 1
            if j < n and tokens[j].value == "{":
                depth = 1
                k = j + 1
                body_toks: List[Token] = []
                while k < n and depth > 0:
                    if tokens[k].value == "{":
                        depth += 1
                    elif tokens[k].value == "}":
                        depth -= 1
                    if depth > 0:
                        body_toks.append(tokens[k])
                    k += 1
                if s_name in structs and dup_structs is not None:
                    dup_structs.append((s_name, s_line))
                structs[s_name] = (body_toks, s_line)
                i = k
                continue

        if tok.value == "(":
            prev_idx = i - 1
            while prev_idx >= 0 and tokens[prev_idx].kind == "PREPROC":
                prev_idx -= 1
            if prev_idx >= 0 and tokens[prev_idx].kind == "IDENT":
                fn_name = tokens[prev_idx].value
                depth = 1
                j = i + 1
                while j < n and depth > 0:
                    if tokens[j].value == "(":
                        depth += 1
                    elif tokens[j].value == ")":
                        depth -= 1
                    j += 1
                k = j
                while k < n and tokens[k].value in ("const", "noexcept", "override", "final"):
                    k += 1
                if k < n and tokens[k].value == "{":
                    h_start = prev_idx
                    while (
                        h_start > 0
                        and tokens[h_start - 1].value not in (";", "}", "{")
                        and tokens[h_start - 1].kind != "PREPROC"
                    ):
                        h_start -= 1
                    header_toks = tokens[h_start:k]
                    header_vals = [t.value for t in header_toks]

                    b_depth = 1
                    m_idx = k + 1
                    body_toks: List[Token] = []
                    while m_idx < n and b_depth > 0:
                        if tokens[m_idx].value == "{":
                            b_depth += 1
                        elif tokens[m_idx].value == "}":
                            b_depth -= 1
                        if b_depth > 0:
                            body_toks.append(tokens[m_idx])
                        m_idx += 1

                    end_line = tokens[m_idx - 1].line if m_idx - 1 < n else tok.line
                    local_vars = set(extract_declared_vars(header_toks).keys()) | set(extract_declared_vars(body_toks).keys())

                    if fn_name in funcs and dup_funcs is not None:
                        dup_funcs.append((fn_name, tokens[h_start].line))

                    funcs[fn_name] = FuncDecl(
                        name=fn_name,
                        header_tokens=header_vals,
                        body_tokens=body_toks,
                        start_line=tokens[h_start].line,
                        end_line=end_line,
                        local_vars=local_vars,
                    )
                    i = m_idx
                    continue
        i += 1

    return funcs, structs


def attach_memory_rules(code: str, funcs: Dict[str, FuncDecl]) -> None:
    lines = code.splitlines()
    for fn in funcs.values():
        slice_lines = lines[max(0, fn.start_line - 1) : min(len(lines), fn.end_line)]
        for line in slice_lines:
            m_take = re.search(
                r"//\s*\[MEMORY_RULE:\s*(?:ПРАВО ВЛАДЕНИЯ \(take\) передано для|OWNERSHIP \(take\) transferred for):\s*([^\]]+?)\s*[-—]",
                line,
            )
            if m_take:
                for p in m_take.group(1).split(","):
                    name = p.strip()
                    if name:
                        fn.take_params.add(name)

            m_borrow = re.search(
                r"//\s*\[MEMORY_RULE:\s*(?:ТОЛЬКО ЧТЕНИЕ/ИСПОЛЬЗОВАНИЕ для|READ-ONLY / BORROWED for):\s*([^\]]+?)\s*[-—]",
                line,
            )
            if m_borrow:
                for p in m_borrow.group(1).split(","):
                    name = p.strip()
                    if name:
                        fn.borrow_params.add(name)


def extract_skeleton_segments(body_tokens: List[Token]) -> List[List[str]]:
    segments: List[List[str]] = []
    cur: List[str] = []
    depth = 0
    for tok in body_tokens:
        if tok.value == "{":
            cur.append("{")
            segments.append(cur)
            cur = []
            depth += 1
        elif tok.value == "}":
            if cur:
                segments.append(cur)
                cur = []
            segments.append(["}"])
            depth = max(0, depth - 1)
        elif tok.value == ";" and depth >= 0:
            cur.append(";")
            segments.append(cur)
            cur = []
        else:
            cur.append(tok.value)
    if cur:
        segments.append(cur)
    return [seg for seg in segments if seg]


def is_subsequence_of_segments(in_segs: List[List[str]], out_tokens: List[Token]) -> Tuple[bool, Optional[List[str]]]:
    out_vals = [t.value for t in out_tokens]
    pos = 0
    n = len(out_vals)

    for seg in in_segs:
        seg_len = len(seg)
        if seg_len == 2 and seg[1] == ";" and seg[0] in ("true", "false"):
            continue
        if seg_len == 5 and seg[0] == "bool" and seg[2] == "=" and seg[3] == "false" and seg[4] == ";":
            var_name = seg[1]
            found_var = False
            for scan in range(pos, n - 2):
                if out_vals[scan] == "bool" and out_vals[scan + 1] == var_name and out_vals[scan + 2] == "=":
                    semi = scan + 3
                    while semi < n and out_vals[semi] != ";":
                        semi += 1
                    if semi < n:
                        pos = semi + 1
                        found_var = True
                        break
            if not found_var:
                return False, seg
            continue

        found = False
        for scan in range(pos, n - seg_len + 1):
            if out_vals[scan : scan + seg_len] == seg:
                pos = scan + seg_len
                found = True
                break
        if not found:
            return False, seg

    return True, None


def strip_trivial_stubs(tokens: List[Token], skeleton_var_names: Set[str]) -> List[Token]:
    """
    Удаляет фиктивные заглушки ((void)x;, static_cast<void>(x);, пустые блоки,
    неизмененный fallback return), чтобы они не засчитывались как решение задачи.
    """
    n = len(tokens)
    skip: Set[int] = set()
    i = 0

    while i < n:
        if (
            i + 4 < n
            and tokens[i].value == "("
            and tokens[i + 1].value == "void"
            and tokens[i + 2].value == ")"
            and tokens[i + 3].kind == "IDENT"
            and tokens[i + 4].value == ";"
        ):
            skip.update(range(i, i + 5))
            i += 5
            continue

        if (
            i + 7 < n
            and tokens[i].value == "static_cast"
            and tokens[i + 1].value == "<"
            and tokens[i + 2].value == "void"
            and tokens[i + 3].value == ">"
            and tokens[i + 4].value == "("
            and tokens[i + 5].kind == "IDENT"
            and tokens[i + 6].value == ")"
            and tokens[i + 7].value == ";"
        ):
            skip.update(range(i, i + 8))
            i += 8
            continue

        if tokens[i].value in (";", "{", "}"):
            skip.add(i)
            i += 1
            continue

        i += 1

    filtered = [t for idx, t in enumerate(tokens) if idx not in skip]

    vals = [t.value for t in filtered]
    if vals in (["return", "false", ";"], ["return", "true", ";"], ["return", ";"], ["return", "0", ";"]):
        return []

    if (
        len(vals) == 5
        and vals[0] == "bool"
        and vals[1] in skeleton_var_names
        and vals[2] == "="
        and vals[3] in ("false", "true")
        and vals[4] == ";"
    ):
        return []

    return filtered