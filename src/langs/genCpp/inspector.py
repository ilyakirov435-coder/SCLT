import re
import sys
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


def _normalize_lang(lang: str) -> str:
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
        kind = m.lastgroup
        val = m.group(0)
        if kind in ("COMMENT",):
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


def extract_includes(code: str) -> Set[str]:
    includes: Set[str] = set()
    for m in re.finditer(r'^\s*#\s*include\s+([<"][^>"]+[>"])', code, re.MULTILINE):
        includes.add(m.group(1))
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


def parse_declarations(tokens: List[Token]) -> Tuple[Dict[str, FuncDecl], Dict[str, List[str]]]:
    funcs: Dict[str, FuncDecl] = {}
    structs: Dict[str, List[str]] = {}
    n = len(tokens)
    i = 0

    while i < n:
        tok = tokens[i]

        if tok.value in ("struct", "class") and i + 1 < n and tokens[i + 1].kind == "IDENT":
            s_name = tokens[i + 1].value
            j = i + 2
            while j < n and tokens[j].value not in ("{", ";"):
                j += 1
            if j < n and tokens[j].value == "{":
                depth = 1
                k = j + 1
                body_vals: List[str] = []
                while k < n and depth > 0:
                    if tokens[k].value == "{":
                        depth += 1
                    elif tokens[k].value == "}":
                        depth -= 1
                    if depth > 0:
                        body_vals.append(tokens[k].value)
                    k += 1
                structs[s_name] = body_vals
                i = k
                continue

        if tok.value == "(":
            prev_idx = i - 1
            while prev_idx >= 0 and tokens[prev_idx].kind in ("PREPROC",):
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
                    while h_start > 0 and tokens[h_start - 1].value not in (";", "}", "{") and tokens[h_start - 1].kind != "PREPROC":
                        h_start -= 1
                    header_vals = [t.value for t in tokens[h_start:k]]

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
                    funcs[fn_name] = FuncDecl(
                        name=fn_name,
                        header_tokens=header_vals,
                        body_tokens=body_toks,
                        start_line=tokens[h_start].line,
                        end_line=end_line,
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
                r"//\s*\[MEMORY_RULE:\s*ПРАВО ВЛАДЕНИЯ \(take\) передано для:\s*([^\]]+?)\s*[-—]",
                line,
            )
            if m_take:
                for p in m_take.group(1).split(","):
                    name = p.strip()
                    if name:
                        fn.take_params.add(name)

            m_borrow = re.search(
                r"//\s*\[MEMORY_RULE:\s*ТОЛЬКО ЧТЕНИЕ/ИСПОЛЬЗОВАНИЕ для:\s*([^\]]+?)\s*[-—]",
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


def _strip_trivial_stubs(tokens: List[Token], skeleton_var_names: Set[str]) -> List[Token]:
    """
    Removes no-op / anti-cheat stub patterns so dummy implementations like:
      (void)x;
      static_cast<void>(x);
      ;
      {}
      bool flag = false;
      return false; (when it's the sole trailing fallback)
    do not count as genuine executable logic.
    """
    n = len(tokens)
    skip: Set[int] = set()
    i = 0

    while i < n:
        # Pattern 1: (void)ident;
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

        # Pattern 2: static_cast<void>(ident);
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

        # Pattern 3: lone semicolon or empty braces
        if tokens[i].value in (";", "{", "}"):
            skip.add(i)
            i += 1
            continue

        i += 1

    filtered = [t for idx, t in enumerate(tokens) if idx not in skip]

    # If the only thing left in the slice is `return false;` or `return true;` or `return;`,
    # it's just the unmodified skeleton fallback return.
    vals = [t.value for t in filtered]
    if vals in (["return", "false", ";"], ["return", "true", ";"], ["return", ";"], ["return", "0", ";"]):
        return []

    # If the only thing left is `bool <flag> = false;` from skeleton context flag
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


class SCLTInspector:
    def __init__(self, input_code: str, output_code: str, lang: str = "eng"):
        self.input_code = input_code
        self.output_code = output_code
        self.lang = _normalize_lang(lang)
        self.issues: List[Issue] = []

    def _msg(self, ru_text: str, eng_text: str) -> str:
        return ru_text if self.lang == "ru" else eng_text

    def add_issue(self, severity: str, category: str, penalty: int, message: str, line: Optional[int] = None) -> None:
        self.issues.append(Issue(severity=severity, category=category, penalty=penalty, message=message, line=line))

    def check_includes(self) -> None:
        in_inc = extract_includes(self.input_code)
        out_inc = extract_includes(self.output_code)

        for inc in sorted(in_inc - out_inc):
            self.add_issue(
                "CRITICAL",
                self._msg("Заголовки", "Headers"),
                15,
                self._msg(
                    f"Удалён обязательный заголовок из каркаса: #include {inc}",
                    f"Required skeleton header removed: #include {inc}",
                ),
            )

        for inc in sorted(out_inc - in_inc):
            self.add_issue(
                "WARNING",
                self._msg("Заголовки", "Headers"),
                5,
                self._msg(
                    f"Добавлен сторонний заголовок, отсутствующий в каркасе: #include {inc}",
                    f"Extra header added that is not in the skeleton: #include {inc}",
                ),
            )

    def check_forbidden_constructs(self, out_tokens: List[Token]) -> None:
        for idx, tok in enumerate(out_tokens):
            if tok.value == "goto":
                self.add_issue(
                    "CRITICAL",
                    self._msg("Безопасность", "Safety"),
                    20,
                    self._msg(
                        "Обнаружен оператор goto.",
                        "Forbidden 'goto' statement detected.",
                    ),
                    line=tok.line,
                )

            if tok.value in ("malloc", "calloc", "realloc", "free") and idx + 1 < len(out_tokens) and out_tokens[idx + 1].value == "(":
                self.add_issue(
                    "CRITICAL",
                    self._msg("Память (C-style)", "Memory (C-style)"),
                    20,
                    self._msg(
                        f"Обнаружен C-style вызов '{tok.value}()' — ручное управление памятью запрещено.",
                        f"C-style memory call '{tok.value}()' detected — manual C memory management is forbidden.",
                    ),
                    line=tok.line,
                )

            if tok.value == "asm":
                self.add_issue(
                    "CRITICAL",
                    self._msg("Безопасность", "Safety"),
                    25,
                    self._msg(
                        "Обнаружена встроенная ассемблерная вставка asm.",
                        "Forbidden inline assembly 'asm' detected.",
                    ),
                    line=tok.line,
                )

    def check_structure_and_signatures(
        self,
        in_funcs: Dict[str, FuncDecl],
        out_funcs: Dict[str, FuncDecl],
        in_structs: Dict[str, List[str]],
        out_structs: Dict[str, List[str]],
    ) -> None:
        for s_name, s_body in in_structs.items():
            if s_name not in out_structs:
                self.add_issue(
                    "CRITICAL",
                    self._msg("Структура данных", "Data Structure"),
                    20,
                    self._msg(
                        f"Удалена базовая структура '{s_name}' из каркаса.",
                        f"Base struct '{s_name}' from skeleton was removed.",
                    ),
                )
            elif out_structs[s_name] != s_body:
                self.add_issue(
                    "CRITICAL",
                    self._msg("Структура данных", "Data Structure"),
                    15,
                    self._msg(
                        f"Изменены поля структуры '{s_name}'.",
                        f"Fields of struct '{s_name}' were modified.",
                    ),
                )

        for fn_name, in_fn in in_funcs.items():
            if fn_name not in out_funcs:
                self.add_issue(
                    "CRITICAL",
                    self._msg("Контракт функций", "Function Contract"),
                    25,
                    self._msg(
                        f"Функция '{fn_name}' из каркаса удалена или переименована.",
                        f"Skeleton function '{fn_name}' was removed or renamed.",
                    ),
                    line=in_fn.start_line,
                )
                continue

            out_fn = out_funcs[fn_name]
            if in_fn.header_tokens != out_fn.header_tokens:
                self.add_issue(
                    "CRITICAL",
                    self._msg("Сигнатура функции", "Function Signature"),
                    20,
                    self._msg(
                        f"Изменена сигнатура функции '{fn_name}': ожидалось '{' '.join(in_fn.header_tokens)}', получено '{' '.join(out_fn.header_tokens)}'.",
                        f"Signature of function '{fn_name}' changed: expected '{' '.join(in_fn.header_tokens)}', got '{' '.join(out_fn.header_tokens)}'.",
                    ),
                    line=out_fn.start_line,
                )

            in_segs = extract_skeleton_segments(in_fn.body_tokens)
            ok, missing_seg = is_subsequence_of_segments(in_segs, out_fn.body_tokens)
            if not ok and missing_seg is not None:
                snippet = " ".join(missing_seg[:10])
                self.add_issue(
                    "CRITICAL",
                    self._msg("Целостность каркаса", "Skeleton Integrity"),
                    20,
                    self._msg(
                        f"Внутри '{fn_name}' удалена или изменена исходная конструкция каркаса: '{snippet}'.",
                        f"Original skeleton construct removed or modified inside '{fn_name}': '{snippet}'.",
                    ),
                    line=out_fn.start_line,
                )

        # Anti-cheat: forbid mutating main() unless main itself contained [AI_TASK]
        if "main" in in_funcs and "main" in out_funcs:
            in_main = in_funcs["main"]
            out_main = out_funcs["main"]
            in_main_slice = "\n".join(self.input_code.splitlines()[in_main.start_line - 1 : in_main.end_line])
            if "[AI_TASK:" not in in_main_slice:
                in_main_vals = [t.value for t in in_main.body_tokens]
                out_main_vals = [t.value for t in out_main.body_tokens]
                if in_main_vals != out_main_vals:
                    self.add_issue(
                        "CRITICAL",
                        self._msg("Целостность main()", "main() Integrity"),
                        25,
                        self._msg(
                            "Обнаружено несанкционированное изменение тела функции main(), не содержащей [AI_TASK].",
                            "Unauthorized modification of main() body detected (main() contained no [AI_TASK]).",
                        ),
                        line=out_main.start_line,
                    )

    def check_memory_ownership(
        self,
        in_funcs: Dict[str, FuncDecl],
        out_funcs: Dict[str, FuncDecl],
    ) -> None:
        for fn_name, in_fn in in_funcs.items():
            if fn_name not in out_funcs:
                continue
            out_fn = out_funcs[fn_name]
            btoks = out_fn.body_tokens

            in_alloc_vars: Set[str] = set()
            for idx, t in enumerate(in_fn.body_tokens):
                if t.value == "new" and idx >= 2 and in_fn.body_tokens[idx - 1].value == "=":
                    in_alloc_vars.add(in_fn.body_tokens[idx - 2].value)

            for idx, t in enumerate(btoks):
                if t.value == "new":
                    prev_var = btoks[idx - 2].value if idx >= 2 and btoks[idx - 1].value == "=" else None
                    if prev_var not in in_alloc_vars:
                        self.add_issue(
                            "CRITICAL",
                            self._msg("Несанкционированный ALLOC", "Unauthorized ALLOC"),
                            25,
                            self._msg(
                                f"Внутри '{fn_name}' обнаружено новое выделение памяти 'new' (разрешено только через ALLOC в DSL).",
                                f"Unauthorized 'new' allocation detected inside '{fn_name}' (allowed only via ALLOC in DSL).",
                            ),
                            line=t.line,
                        )

            deleted_vars: Dict[str, int] = {}
            idx = 0
            while idx < len(btoks):
                if btoks[idx].value == "delete":
                    line_no = btoks[idx].line
                    scan = idx + 1
                    if scan + 1 < len(btoks) and btoks[scan].value == "[" and btoks[scan + 1].value == "]":
                        scan += 2
                    if scan < len(btoks) and btoks[scan].kind == "IDENT":
                        target_var = btoks[scan].value
                        deleted_vars[target_var] = deleted_vars.get(target_var, 0) + 1

                        if target_var in in_fn.borrow_params:
                            self.add_issue(
                                "CRITICAL",
                                self._msg("Нарушение заимствования", "Borrow Violation"),
                                30,
                                self._msg(
                                    f"В '{fn_name}' вызван delete для '{target_var}', но параметр передан БЕЗ права владения (take)!",
                                    f"'delete' called on '{target_var}' in '{fn_name}', but parameter was passed WITHOUT ownership (take)!",
                                ),
                                line=line_no,
                            )
                        elif target_var not in in_fn.take_params and target_var not in in_alloc_vars:
                            self.add_issue(
                                "CRITICAL",
                                self._msg("Несанкционированный delete", "Unauthorized delete"),
                                20,
                                self._msg(
                                    f"В '{fn_name}' вызван delete для невладеемого указателя '{target_var}'.",
                                    f"'delete' called on non-owned pointer '{target_var}' in '{fn_name}'.",
                                ),
                                line=line_no,
                            )
                idx += 1

            for take_var in in_fn.take_params:
                cnt = deleted_vars.get(take_var, 0)
                if cnt == 0:
                    self.add_issue(
                        "CRITICAL",
                        self._msg("Утечка памяти (take)", "Memory Leak (take)"),
                        25,
                        self._msg(
                            f"Функция '{fn_name}' приняла владение (take) над '{take_var}', но память не освобождена (отсутствует delete / delete[]).",
                            f"Function '{fn_name}' took ownership (take) of '{take_var}', but memory was never freed (missing delete / delete[]).",
                        ),
                        line=out_fn.start_line,
                    )
                elif cnt > 1:
                    self.add_issue(
                        "CRITICAL",
                        "Double-Free",
                        30,
                        self._msg(
                            f"В '{fn_name}' переменная '{take_var}' освобождается {cnt} раз(а) — риск Double-Free.",
                            f"Variable '{take_var}' is freed {cnt} time(s) in '{fn_name}' — Double-Free risk.",
                        ),
                        line=out_fn.start_line,
                    )

    def _find_skeleton_tail_line(self, task: AITaskInfo, in_fn: FuncDecl, out_fn: FuncDecl) -> int:
        """
        Finds the line number in out_fn where the next original skeleton statement after `task` begins,
        so we only inspect code belonging to this specific [AI_TASK] block.
        """
        in_after_toks = [t for t in in_fn.body_tokens if t.line > task.line]
        if not in_after_toks:
            return out_fn.end_line

        in_segs = extract_skeleton_segments(in_after_toks)
        # Skip trivial `return false;` / `return true;` because AC functions replace it with `if (...) return ...;`
        meaningful_segs = [
            seg
            for seg in in_segs
            if not (len(seg) == 3 and seg[0] == "return" and seg[1] in ("false", "true") and seg[2] == ";")
            and seg != ["}"]
            and seg != ["{"]
        ]
        if not meaningful_segs:
            return out_fn.end_line

        first_seg = meaningful_segs[0]
        seg_len = len(first_seg)
        out_toks = out_fn.body_tokens
        for i in range(len(out_toks) - seg_len + 1):
            if [t.value for t in out_toks[i : i + seg_len]] == first_seg:
                return out_toks[i].line

        return out_fn.end_line

    def check_ai_tasks_completion(
        self,
        in_funcs: Dict[str, FuncDecl],
        out_funcs: Dict[str, FuncDecl],
    ) -> None:
        in_tasks = extract_ai_tasks(self.input_code, in_funcs)
        out_tasks = extract_ai_tasks(self.output_code, out_funcs)

        if not in_tasks:
            return

        # 1. Anti-cheat: check if AI deleted or altered the [AI_TASK: ...] markers needed for decompilation
        out_raw_set = {t.raw_text for t in out_tasks}
        missing_markers = [t for t in in_tasks if t.raw_text not in out_raw_set]
        if missing_markers:
            for mt in missing_markers:
                self.add_issue(
                    "CRITICAL",
                    self._msg("Целостность маркеров", "Marker Integrity"),
                    15,
                    self._msg(
                        f"Удалён или изменён маркер декомпиляции: {mt.raw_text}",
                        f"Decompilation marker removed or altered: {mt.raw_text}",
                    ),
                    line=mt.line,
                )

        # Group output tasks by owning function
        out_tasks_by_fn: Dict[Optional[str], List[AITaskInfo]] = {}
        for ot in out_tasks:
            out_tasks_by_fn.setdefault(ot.func_name, []).append(ot)

        # Map each input task to its corresponding output task (by raw_text + occurrence order)
        used_out_indices: Set[int] = set()
        unimplemented: List[AITaskInfo] = []
        unused_var_tasks: List[AITaskInfo] = []

        for in_t in in_tasks:
            matched_out: Optional[AITaskInfo] = None
            for idx, out_t in enumerate(out_tasks):
                if idx not in used_out_indices and out_t.raw_text == in_t.raw_text:
                    used_out_indices.add(idx)
                    matched_out = out_t
                    break

            if matched_out is None:
                # Marker was deleted; check if the owning function still changed at all
                if in_t.func_name and in_t.func_name in in_funcs and in_t.func_name in out_funcs:
                    in_fn = in_funcs[in_t.func_name]
                    out_fn = out_funcs[in_t.func_name]
                    if [t.value for t in in_fn.body_tokens] == [t.value for t in out_fn.body_tokens]:
                        unimplemented.append(in_t)
                continue

            fn_name = matched_out.func_name
            if not fn_name or fn_name not in out_funcs or fn_name not in in_funcs:
                # Top-level [AI_TASK] outside functions: check lines between this task and next task
                next_line = len(self.output_code.splitlines()) + 1
                for other_t in out_tasks:
                    if other_t.line > matched_out.line:
                        next_line = other_t.line
                        break
                slice_code = "\n".join(self.output_code.splitlines()[matched_out.line : next_line - 1])
                slice_toks = _strip_trivial_stubs(tokenize_cpp(slice_code), set())
                if not slice_toks:
                    unimplemented.append(matched_out)
                elif matched_out.var_name and not any(
                    t.kind == "IDENT" and t.value == matched_out.var_name for t in slice_toks
                ):
                    unused_var_tasks.append(matched_out)
                continue

            out_fn = out_funcs[fn_name]
            in_fn = in_funcs[fn_name]

            # Determine upper line boundary for this specific task inside `out_fn`:
            # either the next [AI_TASK] in the same function, or the next skeleton statement, or function end.
            upper_line = self._find_skeleton_tail_line(in_t, in_fn, out_fn)
            for sibling in out_tasks_by_fn.get(fn_name, []):
                if sibling.line > matched_out.line:
                    upper_line = min(upper_line, sibling.line)
                    break

            task_toks = [
                t for t in out_fn.body_tokens if matched_out.line < t.line < upper_line
            ]
            # Also handle single-line inline statements if any exist after marker on same line
            meaningful_toks = _strip_trivial_stubs(
                task_toks,
                {matched_out.var_name} if matched_out.var_name else set(),
            )

            if not meaningful_toks:
                unimplemented.append(matched_out)
                continue

            # Anti-cheat: if the task specifies `<var_name>`, verify it is actually referenced in the implementation
            if matched_out.var_name:
                uses_var = any(
                    t.kind == "IDENT" and t.value == matched_out.var_name
                    for t in meaningful_toks
                )
                if not uses_var:
                    unused_var_tasks.append(matched_out)

            # For AC (boolean condition) tasks, ensure at least one `return` statement exists in the implementation
            if matched_out.kind == "AC":
                has_return = any(t.value == "return" for t in meaningful_toks)
                if not has_return:
                    self.add_issue(
                        "WARNING",
                        self._msg("Логика условия (AC)", "Condition Logic (AC)"),
                        10,
                        self._msg(
                            f"В условии AC '{matched_out.abstract_name}' (шаг [{matched_out.key}]) отсутствует оператор return.",
                            f"AC condition '{matched_out.abstract_name}' (step [{matched_out.key}]) has no 'return' statement.",
                        ),
                        line=matched_out.line,
                    )

        if unimplemented:
            if len(unimplemented) == len(in_tasks):
                self.add_issue(
                    "WARNING",
                    self._msg("Полнота реализации", "Implementation Completeness"),
                    15,
                    self._msg(
                        f"Ни одна из {len(in_tasks)} задач [AI_TASK] не была выполнена (код совпадает с шаблоном).",
                        f"None of the {len(in_tasks)} [AI_TASK] markers were implemented (code still matches skeleton).",
                    ),
                    line=unimplemented[0].line,
                )
            else:
                for ut in unimplemented:
                    label = f"[{ut.key}]" if ut.key else ut.description
                    self.add_issue(
                        "WARNING",
                        self._msg("Полнота реализации", "Implementation Completeness"),
                        10,
                        self._msg(
                            f"Задача [AI_TASK] {label} не реализована (отсутствует исполняемый код после маркера).",
                            f"[AI_TASK] {label} is not implemented (no executable statements found after marker).",
                        ),
                        line=ut.line,
                    )

        for uvt in unused_var_tasks:
            label = f"[{uvt.key}]" if uvt.key else uvt.description
            self.add_issue(
                "WARNING",
                self._msg("Использование аргумента", "Argument Usage"),
                8,
                self._msg(
                    f"В реализации задачи {label} не используется обязательный аргумент '<{uvt.var_name}>'.",
                    f"Implementation of task {label} does not use required argument '<{uvt.var_name}>'.",
                ),
                line=uvt.line,
            )

    def run_all_checks(self) -> Tuple[int, str]:
        self.issues.clear()

        in_tokens = tokenize_cpp(self.input_code)
        out_tokens = tokenize_cpp(self.output_code)

        in_funcs, in_structs = parse_declarations(in_tokens)
        out_funcs, out_structs = parse_declarations(out_tokens)

        attach_memory_rules(self.input_code, in_funcs)

        self.check_includes()
        self.check_forbidden_constructs(out_tokens)
        self.check_structure_and_signatures(in_funcs, out_funcs, in_structs, out_structs)
        self.check_memory_ownership(in_funcs, out_funcs)
        self.check_ai_tasks_completion(in_funcs, out_funcs)

        total_penalty = sum(iss.penalty for iss in self.issues)
        score = max(0, 100 - total_penalty)

        has_critical = any(iss.severity == "CRITICAL" for iss in self.issues)
        if score >= 85 and not has_critical:
            level = "ВЫСОКИЙ" if self.lang == "ru" else "HIGH"
        elif score >= 60 and not has_critical:
            level = "СРЕДНИЙ" if self.lang == "ru" else "MEDIUM"
        else:
            level = "НИЗКИЙ" if self.lang == "ru" else "LOW"

        return score, level


def format_report(
    inspector: SCLTInspector,
    score: int,
    level: str,
    new_funcs: List[str],
    lang: Optional[str] = None,
) -> str:
    eff_lang = _normalize_lang(lang if lang is not None else getattr(inspector, "lang", "eng"))
    lines: List[str] = []
    lines.append("=" * 68)
    if eff_lang == "ru":
        lines.append(f"  ОТЧЁТ АНАЛИЗАТОРА SCLT  |  ДОВЕРИЕ: {score}/100 ({level})")
    else:
        lines.append(f"  SCLT INSPECTOR REPORT  |  TRUST: {score}/100 ({level})")
    lines.append("=" * 68)

    if new_funcs:
        if eff_lang == "ru":
            lines.append(f"  Новые вспомогательные функции ИИ: {', '.join(new_funcs)}")
        else:
            lines.append(f"  New AI helper functions: {', '.join(new_funcs)}")
        lines.append("-" * 68)

    if not inspector.issues:
        if eff_lang == "ru":
            lines.append("  [OK] Нарушений контракта, памяти и правил не обнаружено.")
        else:
            lines.append("  [OK] No contract, memory, or rule violations detected.")
    else:
        for iss in inspector.issues:
            if eff_lang == "ru":
                loc = f" (строка ~{iss.line})" if iss.line else ""
                lines.append(f"  [{iss.severity}] [{iss.category}]{loc} (-{iss.penalty} баллов):")
            else:
                loc = f" (line ~{iss.line})" if iss.line else ""
                lines.append(f"  [{iss.severity}] [{iss.category}]{loc} (-{iss.penalty} pts):")
            lines.append(f"      {iss.message}")

    lines.append("=" * 68)
    return "\n".join(lines)


def main() -> None:
    if len(sys.argv) < 3:
        print("Usage: python inspector.py <input.cpp> <output.cpp> [eng|ru]")
        sys.exit(1)

    lang = sys.argv[3] if len(sys.argv) > 3 else "eng"

    with open(sys.argv[1], "r", encoding="utf-8") as f:
        in_code = f.read()
    with open(sys.argv[2], "r", encoding="utf-8") as f:
        out_code = f.read()

    inspector = SCLTInspector(in_code, out_code, lang=lang)
    score, level = inspector.run_all_checks()

    in_funcs, _ = parse_declarations(tokenize_cpp(in_code))
    out_funcs, _ = parse_declarations(tokenize_cpp(out_code))
    new_funcs = [fn for fn in out_funcs if fn not in in_funcs]

    print(format_report(inspector, score, level, new_funcs, lang=lang))
    sys.exit(0 if level not in ("НИЗКИЙ", "LOW") else 2)


if __name__ == "__main__":
    main()
