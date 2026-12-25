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


def extract_ai_tasks(code: str) -> List[Tuple[int, str]]:
    tasks: List[Tuple[int, str]] = []
    for idx, line in enumerate(code.splitlines(), start=1):
        m = re.search(r"//\s*\[AI_TASK:\s*(.+?)\]\s*$", line)
        if m:
            tasks.append((idx, m.group(1).strip()))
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


class SCLTInspector:
    def __init__(self, input_code: str, output_code: str):
        self.input_code = input_code
        self.output_code = output_code
        self.issues: List[Issue] = []

    def add_issue(self, severity: str, category: str, penalty: int, message: str, line: Optional[int] = None) -> None:
        self.issues.append(Issue(severity=severity, category=category, penalty=penalty, message=message, line=line))

    def check_includes(self) -> None:
        in_inc = extract_includes(self.input_code)
        out_inc = extract_includes(self.output_code)

        for inc in sorted(in_inc - out_inc):
            self.add_issue(
                "CRITICAL",
                "Заголовки",
                15,
                f"Удалён обязательный заголовок из каркаса: #include {inc}",
            )

        for inc in sorted(out_inc - in_inc):
            self.add_issue(
                "WARNING",
                "Заголовки",
                5,
                f"Добавлен сторонний заголовок, отсутствующий в каркасе: #include {inc}",
            )

    def check_forbidden_constructs(self, out_tokens: List[Token]) -> None:
        for idx, tok in enumerate(out_tokens):
            if tok.value == "goto":
                self.add_issue(
                    "CRITICAL",
                    "Безопасность",
                    20,
                    "Обнаружен оператор goto.",
                    line=tok.line,
                )

            if tok.value in ("malloc", "calloc", "realloc", "free") and idx + 1 < len(out_tokens) and out_tokens[idx + 1].value == "(":
                self.add_issue(
                    "CRITICAL",
                    "Память (C-style)",
                    20,
                    f"Обнаружен C-style вызов '{tok.value}()' — ручное управление памятью запрещено.",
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
                    "Структура данных",
                    20,
                    f"Удалена базовая структура '{s_name}' из каркаса.",
                )
            elif out_structs[s_name] != s_body:
                self.add_issue(
                    "CRITICAL",
                    "Структура данных",
                    15,
                    f"Изменены поля структуры '{s_name}'.",
                )

        for fn_name, in_fn in in_funcs.items():
            if fn_name not in out_funcs:
                self.add_issue(
                    "CRITICAL",
                    "Контракт функций",
                    25,
                    f"Функция '{fn_name}' из каркаса удалена или переименована.",
                    line=in_fn.start_line,
                )
                continue

            out_fn = out_funcs[fn_name]
            if in_fn.header_tokens != out_fn.header_tokens:
                self.add_issue(
                    "CRITICAL",
                    "Сигнатура функции",
                    20,
                    f"Изменена сигнатура функции '{fn_name}': ожидалось '{' '.join(in_fn.header_tokens)}', получено '{' '.join(out_fn.header_tokens)}'.",
                    line=out_fn.start_line,
                )

            in_segs = extract_skeleton_segments(in_fn.body_tokens)
            ok, missing_seg = is_subsequence_of_segments(in_segs, out_fn.body_tokens)
            if not ok and missing_seg is not None:
                snippet = " ".join(missing_seg[:10])
                self.add_issue(
                    "CRITICAL",
                    "Целостность каркаса",
                    20,
                    f"Внутри '{fn_name}' удалена или изменена исходная конструкция каркаса: '{snippet}'.",
                    line=out_fn.start_line,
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
                            "Несанкционированный ALLOC",
                            25,
                            f"Внутри '{fn_name}' обнаружено новое выделение памяти 'new' (разрешено только через ALLOC в DSL).",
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
                                "Нарушение заимствования",
                                30,
                                f"В '{fn_name}' вызван delete для '{target_var}', но параметр передан БЕЗ права владения (take)!",
                                line=line_no,
                            )
                        elif target_var not in in_fn.take_params and target_var not in in_alloc_vars:
                            self.add_issue(
                                "CRITICAL",
                                "Несанкционированный delete",
                                20,
                                f"В '{fn_name}' вызван delete для невладеемого указателя '{target_var}'.",
                                line=line_no,
                            )
                idx += 1

            for take_var in in_fn.take_params:
                cnt = deleted_vars.get(take_var, 0)
                if cnt == 0:
                    self.add_issue(
                        "CRITICAL",
                        "Утечка памяти (take)",
                        25,
                        f"Функция '{fn_name}' приняла владение (take) над '{take_var}', но память не освобождена (отсутствует delete / delete[]).",
                        line=out_fn.start_line,
                    )
                elif cnt > 1:
                    self.add_issue(
                        "CRITICAL",
                        "Double-Free",
                        30,
                        f"В '{fn_name}' переменная '{take_var}' освобождается {cnt} раз(а) — риск Double-Free.",
                        line=out_fn.start_line,
                    )

    def check_ai_tasks_completion(self) -> None:
        in_tasks = extract_ai_tasks(self.input_code)
        out_tasks = extract_ai_tasks(self.output_code)

        if not in_tasks:
            return

        out_task_texts = [txt for _, txt in out_tasks]
        remaining = sum(1 for _, txt in in_tasks if txt in out_task_texts)

        if remaining == len(in_tasks):
            self.add_issue(
                "WARNING",
                "Полнота реализации",
                15,
                f"Ни одна из {len(in_tasks)} задач [AI_TASK] не была выполнена (код совпадает с шаблоном).",
            )
        elif remaining > 0:
            self.add_issue(
                "INFO",
                "Полнота реализации",
                5 * remaining,
                f"Остались невыполненные маркеры [AI_TASK]: {remaining} из {len(in_tasks)}.",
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
        self.check_ai_tasks_completion()

        total_penalty = sum(iss.penalty for iss in self.issues)
        score = max(0, 100 - total_penalty)

        has_critical = any(iss.severity == "CRITICAL" for iss in self.issues)
        if score >= 85 and not has_critical:
            level = "ВЫСОКИЙ"
        elif score >= 60 and not has_critical:
            level = "СРЕДНИЙ"
        else:
            level = "НИЗКИЙ"

        return score, level


def format_report(inspector: SCLTInspector, score: int, level: str, new_funcs: List[str]) -> str:
    lines: List[str] = []
    lines.append("=" * 68)
    lines.append(f"  ОТЧЁТ АНАЛИЗАТОРА SCLT  |  ДОВЕРИЕ: {score}/100 ({level})")
    lines.append("=" * 68)

    if new_funcs:
        lines.append(f"  Новые вспомогательные функции ИИ: {', '.join(new_funcs)}")
        lines.append("-" * 68)

    if not inspector.issues:
        lines.append("  [OK] Нарушений контракта, памяти и правил не обнаружено.")
    else:
        for iss in inspector.issues:
            loc = f" (строка ~{iss.line})" if iss.line else ""
            lines.append(f"  [{iss.severity}] [{iss.category}]{loc} (-{iss.penalty} баллов):")
            lines.append(f"      {iss.message}")

    lines.append("=" * 68)
    return "\n".join(lines)


def main() -> None:
    if len(sys.argv) < 3:
        print("Использование: python inspector.py <input.cpp> <output.cpp>")
        sys.exit(1)

    with open(sys.argv[1], "r", encoding="utf-8") as f:
        in_code = f.read()
    with open(sys.argv[2], "r", encoding="utf-8") as f:
        out_code = f.read()

    inspector = SCLTInspector(in_code, out_code)
    score, level = inspector.run_all_checks()

    in_funcs, _ = parse_declarations(tokenize_cpp(in_code))
    out_funcs, _ = parse_declarations(tokenize_cpp(out_code))
    new_funcs = [fn for fn in out_funcs if fn not in in_funcs]

    print(format_report(inspector, score, level, new_funcs))
    sys.exit(0 if level != "НИЗКИЙ" else 2)


if __name__ == "__main__":
    main()
