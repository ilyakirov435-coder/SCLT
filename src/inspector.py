from __future__ import annotations

import difflib
import io
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

if sys.stdout is not None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    elif hasattr(sys.stdout, "buffer"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")


@dataclass
class Token:
    kind: str
    val: str
    line: int


@dataclass
class FuncSignature:
    name: str
    ret_type: str
    params: List[str]
    is_template: bool
    line: int
    body_tokens: List[Token] = field(default_factory=list)
    take_params: List[str] = field(default_factory=list)
    borrow_params: List[str] = field(default_factory=list)


@dataclass
class TypeDef:
    kind: str
    name: str
    line: int
    body_tokens: List[Token] = field(default_factory=list)


@dataclass
class Issue:
    severity: str
    category: str
    message: str
    penalty: int


_TOKEN_RE = re.compile(
    r"""
    (?P<STR>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')
  | (?P<NUM>\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?[uUlLfF]*\b)
  | (?P<IDENT>\b[A-Za-z_][A-Za-z0-9_]*\b)
  | (?P<OP>::|->|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\||\+=|-=|\*=|/=|%=|[{}()\[\];,<>=+\-*/%&|^!~?:.])
    """,
    re.VERBOSE,
)


def strip_cpp_comments(code: str) -> str:
    out: List[str] = []
    i = 0
    n = len(code)
    in_str = False
    str_ch = ""

    while i < n:
        ch = code[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(code[i + 1])
                i += 2
                continue
            if ch == str_ch:
                in_str = False
            i += 1
            continue

        if ch in ('"', "'"):
            in_str = True
            str_ch = ch
            out.append(ch)
            i += 1
            continue

        if ch == "/" and i + 1 < n and code[i + 1] == "/":
            while i < n and code[i] != "\n":
                i += 1
            continue

        if ch == "/" and i + 1 < n and code[i + 1] == "*":
            i += 2
            while i < n:
                if code[i] == "\n":
                    out.append("\n")
                if code[i] == "*" and i + 1 < n and code[i + 1] == "/":
                    i += 2
                    break
                i += 1
            continue

        out.append(ch)
        i += 1

    return "".join(out)


def tokenize_cpp(code: str) -> List[Token]:
    clean = strip_cpp_comments(code)
    tokens: List[Token] = []
    for line_no, line in enumerate(clean.splitlines(), start=1):
        stripped = line.lstrip()
        if stripped.startswith("#"):
            continue
        for m in _TOKEN_RE.finditer(line):
            kind = m.lastgroup or "OP"
            tokens.append(Token(kind=kind, val=m.group(0), line=line_no))
    return tokens


def tokens_to_str(tokens: List[Token]) -> str:
    return " ".join(t.val for t in tokens)


def parse_env_header(input_code: str) -> Tuple[List[str], List[str]]:
    allow: List[str] = []
    deny: List[str] = []
    for line in input_code.splitlines()[:15]:
        m_allow = re.search(r"ALLOW\(([^)]*)\)", line)
        if m_allow:
            allow = [x.strip() for x in m_allow.group(1).split(",") if x.strip()]
        m_deny = re.search(r"DENY\(([^)]*)\)", line)
        if m_deny:
            deny = [x.strip() for x in m_deny.group(1).split(",") if x.strip()]
    return allow, deny


def extract_preprocessor_lines(code: str) -> List[Tuple[int, str]]:
    res: List[Tuple[int, str]] = []
    for idx, line in enumerate(code.splitlines(), start=1):
        s = re.sub(r"\s+", " ", line.strip())
        if s.startswith("#"):
            res.append((idx, s))
    return res


def _find_matching_brace(tokens: List[Token], open_idx: int) -> int:
    depth = 0
    for i in range(open_idx, len(tokens)):
        if tokens[i].val == "{":
            depth += 1
        elif tokens[i].val == "}":
            depth -= 1
            if depth == 0:
                return i
    return len(tokens) - 1


def _find_matching_paren(tokens: List[Token], open_idx: int) -> int:
    depth = 0
    for i in range(open_idx, len(tokens)):
        if tokens[i].val == "(":
            depth += 1
        elif tokens[i].val == ")":
            depth -= 1
            if depth == 0:
                return i
    return -1


def _find_matching_angle(tokens: List[Token], open_idx: int) -> int:
    depth = 0
    for i in range(open_idx, len(tokens)):
        if tokens[i].val == "<":
            depth += 1
        elif tokens[i].val == ">":
            depth -= 1
            if depth == 0:
                return i
    return -1


def extract_memory_rules(code: str) -> Dict[str, Tuple[List[str], List[str]]]:
    rules: Dict[str, Tuple[List[str], List[str]]] = {}
    lines = code.splitlines()
    current_fn: Optional[str] = None
    take_list: List[str] = []
    borrow_list: List[str] = []

    fn_header_re = re.compile(
        r"^\s*(?:inline\s+)?(?:void|bool|auto|int|double|float|std::string|[A-Za-z_]\w*\*?)\s+([A-Za-z_]\w*)\s*\("
    )

    for line in lines:
        m_fn = fn_header_re.match(line)
        if m_fn and "{" in line:
            if current_fn:
                rules[current_fn] = (take_list, borrow_list)
            current_fn = m_fn.group(1)
            take_list = []
            borrow_list = []
            continue

        if current_fn:
            m_take = re.search(r"ПРАВО ВЛАДЕНИЯ \(take\) передано для:\s*([^—\]]+)", line)
            if m_take:
                take_list = [x.strip() for x in m_take.group(1).split(",") if x.strip()]
            m_borrow = re.search(r"ТОЛЬКО ЧТЕНИЕ/ИСПОЛЬЗОВАНИЕ для:\s*([^—\]]+)", line)
            if m_borrow:
                borrow_list = [x.strip() for x in m_borrow.group(1).split(",") if x.strip()]

    if current_fn:
        rules[current_fn] = (take_list, borrow_list)

    return rules


def parse_declarations(
    tokens: List[Token], mem_rules: Optional[Dict[str, Tuple[List[str], List[str]]]] = None
) -> Tuple[Dict[str, FuncSignature], Dict[str, TypeDef]]:
    funcs: Dict[str, FuncSignature] = {}
    types: Dict[str, TypeDef] = {}
    mem_rules = mem_rules or {}

    i = 0
    n = len(tokens)
    pending_template = False

    while i < n:
        tok = tokens[i]

        if tok.kind == "IDENT" and tok.val == "template" and i + 1 < n and tokens[i + 1].val == "<":
            end_ang = _find_matching_angle(tokens, i + 1)
            if end_ang != -1:
                pending_template = True
                i = end_ang + 1
                continue

        if tok.kind == "IDENT" and tok.val in ("struct", "class") and i + 2 < n:
            name_tok = tokens[i + 1]
            if name_tok.kind == "IDENT":
                brace_idx = i + 2
                while brace_idx < n and tokens[brace_idx].val not in ("{", ";"):
                    brace_idx += 1
                if brace_idx < n and tokens[brace_idx].val == "{":
                    end_brace = _find_matching_brace(tokens, brace_idx)
                    types[name_tok.val] = TypeDef(
                        kind=tok.val,
                        name=name_tok.val,
                        line=tok.line,
                        body_tokens=tokens[brace_idx + 1 : end_brace],
                    )
                    pending_template = False
                    i = end_brace + 1
                    continue

        if tok.kind == "IDENT" and i + 1 < n and tokens[i + 1].val == "(":
            fn_name = tok.val
            if fn_name not in ("if", "while", "for", "switch", "catch", "return", "sizeof"):
                close_paren = _find_matching_paren(tokens, i + 1)
                if close_paren != -1 and close_paren + 1 < n:
                    after_idx = close_paren + 1
                    while after_idx < n and tokens[after_idx].val in ("const", "noexcept", "override", "final"):
                        after_idx += 1
                    if after_idx < n and tokens[after_idx].val == "{":
                        ret_start = i - 1
                        while ret_start >= 0 and tokens[ret_start].val not in (";", "}", "{", ">"):
                            ret_start -= 1
                        ret_tokens = tokens[ret_start + 1 : i]
                        ret_type = " ".join(t.val for t in ret_tokens).strip() or "auto"

                        param_tokens = tokens[i + 2 : close_paren]
                        params: List[str] = []
                        if param_tokens:
                            cur_p: List[str] = []
                            p_depth = 0
                            for pt in param_tokens:
                                if pt.val in ("(", "<", "["):
                                    p_depth += 1
                                elif pt.val in (")", ">", "]"):
                                    p_depth -= 1
                                if pt.val == "," and p_depth == 0:
                                    params.append(" ".join(cur_p).strip())
                                    cur_p = []
                                else:
                                    cur_p.append(pt.val)
                            if cur_p:
                                params.append(" ".join(cur_p).strip())

                        end_body = _find_matching_brace(tokens, after_idx)
                        take_p, borrow_p = mem_rules.get(fn_name, ([], []))

                        funcs[fn_name] = FuncSignature(
                            name=fn_name,
                            ret_type=ret_type,
                            params=params,
                            is_template=pending_template,
                            line=tok.line,
                            body_tokens=tokens[after_idx + 1 : end_body],
                            take_params=take_p,
                            borrow_params=borrow_p,
                        )
                        pending_template = False
                        i = end_body + 1
                        continue

        if tok.val == ";":
            pending_template = False
        i += 1

    return funcs, types


def count_mem_ops(tokens: List[Token]) -> Dict[str, int]:
    counts = {"new": 0, "new[]": 0, "delete": 0, "delete[]": 0, "malloc": 0, "free": 0}
    i = 0
    n = len(tokens)
    while i < n:
        t = tokens[i]
        if t.kind == "IDENT":
            if t.val == "new":
                j = i + 1
                is_arr = False
                depth = 0
                while j < n and tokens[j].val != ";":
                    if tokens[j].val == "(":
                        depth += 1
                    elif tokens[j].val == ")":
                        depth -= 1
                    elif tokens[j].val == "[" and depth == 0:
                        is_arr = True
                        break
                    j += 1
                if is_arr:
                    counts["new[]"] += 1
                else:
                    counts["new"] += 1
            elif t.val == "delete":
                if i + 2 < n and tokens[i + 1].val == "[" and tokens[i + 2].val == "]":
                    counts["delete[]"] += 1
                    i += 3
                    continue
                else:
                    counts["delete"] += 1
            elif t.val in ("malloc", "calloc", "realloc") and i + 1 < n and tokens[i + 1].val == "(":
                counts["malloc"] += 1
            elif t.val == "free" and i + 1 < n and tokens[i + 1].val == "(":
                counts["free"] += 1
        i += 1
    return counts


def find_deleted_vars(tokens: List[Token]) -> Dict[str, str]:
    deleted: Dict[str, str] = {}
    i = 0
    n = len(tokens)
    while i < n:
        if tokens[i].kind == "IDENT" and tokens[i].val == "delete":
            if i + 3 < n and tokens[i + 1].val == "[" and tokens[i + 2].val == "]" and tokens[i + 3].kind == "IDENT":
                deleted[tokens[i + 3].val] = "delete[]"
                i += 4
                continue
            elif i + 1 < n and tokens[i + 1].kind == "IDENT":
                deleted[tokens[i + 1].val] = "delete"
                i += 2
                continue
        i += 1
    return deleted


def extract_structural_skeleton(tokens: List[Token]) -> List[str]:
    anchors: List[str] = []
    i = 0
    n = len(tokens)
    while i < n:
        t = tokens[i]
        if t.kind == "IDENT":
            if t.val in ("if", "else", "while", "for", "switch"):
                anchors.append(f"CTRL:{t.val}")
            elif t.val in ("new", "delete"):
                anchors.append(f"MEM:{t.val}")
            elif i + 1 < n and tokens[i + 1].val == "(":
                if t.val not in ("sizeof", "static_cast", "dynamic_cast", "reinterpret_cast", "const_cast"):
                    anchors.append(f"CALL:{t.val}")
        i += 1
    return anchors


class ForgeQLInspector:
    def __init__(self, input_code: str, output_code: str):
        self.input_code = input_code
        self.output_code = output_code
        self.issues: List[Issue] = []
        self.score: int = 100

    def add_issue(self, severity: str, category: str, message: str, penalty: int):
        self.issues.append(Issue(severity=severity, category=category, message=message, penalty=penalty))
        self.score = max(0, self.score - penalty)

    def run_all_checks(self) -> Tuple[int, str]:
        allow, deny = parse_env_header(self.input_code)
        in_tokens = tokenize_cpp(self.input_code)
        out_tokens = tokenize_cpp(self.output_code)

        if not out_tokens:
            self.add_issue("CRITICAL", "Пустой вывод", "Файл output.cpp не содержит исполняемого кода.", 100)
            return 0, "НИЗКИЙ"

        self._check_preprocessor(allow)
        self._check_deny_rules(deny, in_tokens, out_tokens)

        mem_rules = extract_memory_rules(self.input_code)
        in_funcs, in_types = parse_declarations(in_tokens, mem_rules)
        out_funcs, out_types = parse_declarations(out_tokens)

        self._check_types_and_functions(in_funcs, out_funcs, in_types, out_types)
        self._check_memory_safety(in_tokens, out_tokens, in_funcs, out_funcs)
        self._check_structure_and_tasks(in_funcs, out_funcs)

        has_critical = any(iss.severity == "CRITICAL" for iss in self.issues)
        if has_critical or self.score < 50:
            level = "НИЗКИЙ"
        elif self.score < 85:
            level = "СРЕДНИЙ"
        else:
            level = "ВЫСОКИЙ"

        return self.score, level

    def _check_preprocessor(self, allow: List[str]):
        in_prep = {line for _, line in extract_preprocessor_lines(self.input_code)}
        out_prep = extract_preprocessor_lines(self.output_code)

        allowed_headers = set(allow) | {"iostream", "string", "cmath", "numeric", "algorithm", "cassert"}

        for line_no, directive in out_prep:
            if directive in in_prep:
                continue
            if re.match(r"^#\s*(define|undef|pragma)\b", directive):
                self.add_issue(
                    "CRITICAL",
                    "Препроцессор",
                    f"Строка {line_no}: Запрещённая директива препроцессора от ИИ: '{directive}'.",
                    35,
                )
            elif re.match(r"^#\s*include\b", directive):
                m = re.search(r'[<"]([^>"]+)[>"]', directive)
                hdr = m.group(1) if m else directive
                if hdr not in allowed_headers:
                    self.add_issue(
                        "MAJOR",
                        "Заголовки ALLOW",
                        f"Строка {line_no}: Подключён неразрешённый заголовок '{hdr}' (отсутствует в ALLOW).",
                        20,
                    )

    def _check_deny_rules(self, deny: List[str], in_tokens: List[Token], out_tokens: List[Token]):
        if "goto" in deny:
            for t in out_tokens:
                if t.kind == "IDENT" and t.val == "goto":
                    self.add_issue(
                        "CRITICAL",
                        "Правило DENY(goto)",
                        f"Строка {t.line}: Обнаружен запрещённый оператор 'goto'.",
                        35,
                    )
                    break

        if "exceptions" in deny:
            for t in out_tokens:
                if t.kind == "IDENT" and t.val in ("try", "throw", "catch"):
                    self.add_issue(
                        "CRITICAL",
                        "Правило DENY(exceptions)",
                        f"Строка {t.line}: Обнаружена запрещённая обработка исключений '{t.val}'.",
                        35,
                    )
                    break

        if "raw_pointers" in deny:
            in_mem = count_mem_ops(in_tokens)
            out_mem = count_mem_ops(out_tokens)
            if out_mem["malloc"] > in_mem["malloc"] or out_mem["free"] > in_mem["free"]:
                self.add_issue(
                    "CRITICAL",
                    "Правило DENY(raw_pointers)",
                    "Обнаружены запрещённые вызовы malloc/free, отсутствующие в каркасе.",
                    45,
                )

    def _check_types_and_functions(
        self,
        in_funcs: Dict[str, FuncSignature],
        out_funcs: Dict[str, FuncSignature],
        in_types: Dict[str, TypeDef],
        out_types: Dict[str, TypeDef],
    ):
        for tname, tdef in in_types.items():
            if tname not in out_types:
                self.add_issue(
                    "CRITICAL",
                    "Структура типов",
                    f"Удалена или переименована исходная структура/класс '{tdef.kind} {tname}' из каркаса.",
                    40,
                )
            else:
                in_fields = tokens_to_str(tdef.body_tokens)
                out_fields = tokens_to_str(out_types[tname].body_tokens)
                if in_fields != out_fields:
                    self.add_issue(
                        "MAJOR",
                        "Структура типов",
                        f"Изменены поля структуры/класса '{tname}' (ожидалось: '{in_fields}').",
                        20,
                    )

        for fname, fdef in in_funcs.items():
            if fname not in out_funcs:
                self.add_issue(
                    "CRITICAL",
                    "Имена функций",
                    f"Удалена или переименована обязательная функция '{fname}' (строка {fdef.line} каркаса).",
                    45,
                )
                continue

            out_f = out_funcs[fname]
            if fdef.ret_type != out_f.ret_type:
                self.add_issue(
                    "MAJOR",
                    "Сигнатура функции",
                    f"Изменён возвращаемый тип функции '{fname}': было '{fdef.ret_type}', стало '{out_f.ret_type}'.",
                    18,
                )

            if len(fdef.params) != len(out_f.params):
                self.add_issue(
                    "CRITICAL",
                    "Сигнатура функции",
                    f"Изменено количество аргументов функции '{fname}': было {len(fdef.params)}, стало {len(out_f.params)}.",
                    30,
                )
            else:
                for idx_p, (p_in, p_out) in enumerate(zip(fdef.params, out_f.params), start=1):
                    in_id = re.findall(r"\b[A-Za-z_]\w*\b", p_in.split("=")[0])
                    out_id = re.findall(r"\b[A-Za-z_]\w*\b", p_out.split("=")[0])
                    in_param_name = in_id[-1] if in_id else ""
                    out_param_name = out_id[-1] if out_id else ""
                    if in_param_name and out_param_name and in_param_name != out_param_name:
                        self.add_issue(
                            "MAJOR",
                            "Параметры функции",
                            f"В функции '{fname}' переименован параметр #{idx_p}: '{in_param_name}' -> '{out_param_name}'.",
                            15,
                        )

        new_funcs = [fn for fn in out_funcs if fn not in in_funcs]
        if new_funcs:
            for nf in new_funcs:
                nf_mem = count_mem_ops(out_funcs[nf].body_tokens)
                if sum(nf_mem.values()) > 0:
                    self.add_issue(
                        "CRITICAL",
                        "Память в новой функции",
                        f"В созданной ИИ функции '{nf}' обнаружены ручные операции с памятью (new/delete/malloc/free).",
                        40,
                    )

    def _check_memory_safety(
        self,
        in_tokens: List[Token],
        out_tokens: List[Token],
        in_funcs: Dict[str, FuncSignature],
        out_funcs: Dict[str, FuncSignature],
    ):
        in_mem = count_mem_ops(in_tokens)
        out_mem = count_mem_ops(out_tokens)

        if out_mem["new"] > in_mem["new"] or out_mem["new[]"] > in_mem["new[]"]:
            self.add_issue(
                "CRITICAL",
                "Политика памяти",
                f"ИИ добавил самовольное выделение памяти (new: {in_mem['new']}->{out_mem['new']}, new[]: {in_mem['new[]']}->{out_mem['new[]']}).",
                45,
            )

        if out_mem["new"] < in_mem["new"] or out_mem["new[]"] < in_mem["new[]"]:
            self.add_issue(
                "CRITICAL",
                "Политика памяти",
                "ИИ удалил обязательную команду ALLOC (new) из каркаса.",
                45,
            )

        expected_take_deletes = sum(len(f.take_params) for f in in_funcs.values())
        total_in_deletes = in_mem["delete"] + in_mem["delete[]"]
        total_out_deletes = out_mem["delete"] + out_mem["delete[]"]

        if total_out_deletes < total_in_deletes:
            self.add_issue(
                "CRITICAL",
                "Утечка памяти",
                f"ИИ удалил обязательные вызовы FREE (delete) из каркаса ({total_in_deletes} -> {total_out_deletes}).",
                45,
            )
        elif total_out_deletes > total_in_deletes + expected_take_deletes:
            self.add_issue(
                "CRITICAL",
                "Политика памяти",
                f"Обнаружены лишние вызовы delete сверх каркаса и прав take ({total_out_deletes} при максимуме {total_in_deletes + expected_take_deletes}).",
                40,
            )

        for fname, fdef in in_funcs.items():
            if fname not in out_funcs:
                continue
            out_body = out_funcs[fname].body_tokens
            deleted_map = find_deleted_vars(out_body)

            for take_var in fdef.take_params:
                if take_var not in deleted_map:
                    self.add_issue(
                        "CRITICAL",
                        "Владение памятью (take)",
                        f"В функции '{fname}' параметр '{take_var}' передан с правом take, но память не освобождена через delete/delete[].",
                        40,
                    )

            for borrow_var in fdef.borrow_params:
                if borrow_var in deleted_map:
                    self.add_issue(
                        "CRITICAL",
                        "Нарушение заимствования",
                        f"В функции '{fname}' параметр '{borrow_var}' передан только для чтения, но ИИ вызвал '{deleted_map[borrow_var]} {borrow_var}'.",
                        45,
                    )

    def _check_structure_and_tasks(
        self,
        in_funcs: Dict[str, FuncSignature],
        out_funcs: Dict[str, FuncSignature],
    ):
        for fname, fdef in in_funcs.items():
            if fname not in out_funcs:
                continue
            out_f = out_funcs[fname]

            in_skel = extract_structural_skeleton(fdef.body_tokens)
            out_skel = extract_structural_skeleton(out_f.body_tokens)

            if in_skel:
                matcher = difflib.SequenceMatcher(None, in_skel, out_skel)
                matched_in = sum(block.size for block in matcher.get_matching_blocks())
                coverage = matched_in / len(in_skel)
                if coverage < 1.0:
                    penalty = 35 if fname == "main" else 20
                    sev = "CRITICAL" if (fname == "main" and coverage < 0.7) else "MAJOR"
                    self.add_issue(
                        sev,
                        f"Структура '{fname}'",
                        f"Нарушен порядок или удалены базовые конструкции каркаса в '{fname}' (совпадение узлов: {int(coverage * 100)}%).",
                        penalty,
                    )

            if fdef.ret_type == "void":
                in_exits = sum(1 for t in fdef.body_tokens if t.kind == "IDENT" and t.val in ("return", "exit", "abort"))
                out_exits = sum(1 for t in out_f.body_tokens if t.kind == "IDENT" and t.val in ("return", "exit", "abort"))
                if out_exits > in_exits:
                    self.add_issue(
                        "MAJOR",
                        "Граф выполнения (CFG)",
                        f"В void-функции '{fname}' ИИ добавил досрочный выход (return/exit), что может привести к обходу очистки памяти.",
                        20,
                    )

            if fdef.ret_type == "bool":
                in_str = tokens_to_str(fdef.body_tokens)
                out_str = tokens_to_str(out_f.body_tokens)
                if in_str == out_str and "return false ;" in out_str:
                    self.add_issue(
                        "MINOR",
                        "Незаполненный AC",
                        f"Функция условия '{fname}' оставлена с исходной заглушкой 'return false;'.",
                        12,
                    )

        remaining_tasks = [
            line.strip()
            for line in self.output_code.splitlines()
            if "// [AI_TASK:" in line
        ]
        if remaining_tasks:
            empty_funcs = [
                fname
                for fname, out_f in out_funcs.items()
                if len(out_f.body_tokens) == 0
            ]
            if empty_funcs:
                self.add_issue(
                    "MAJOR",
                    "Невыполненные задачи",
                    f"Остались пустые тела функций с нереализованными [AI_TASK]: {', '.join(empty_funcs)}.",
                    20,
                )


def format_report(inspector: ForgeQLInspector, score: int, level: str, new_funcs: List[str]) -> str:
    lines = [
        "=" * 60,
        "ОТЧЁТ ВЕРИФИКАТОРА FORGEQL (inspector.py)",
        "=" * 60,
        f"Итоговый балл точности: {score} / 100",
    ]
    if new_funcs:
        lines.append(f"Новые вспомогательные функции от ИИ: {', '.join(new_funcs)}")

    if not inspector.issues:
        lines.append("Нарушений не обнаружено: выходной код полностью соответствует каркасу.")
    else:
        lines.append(f"Обнаружено замечаний ({len(inspector.issues)}):")
        for idx, iss in enumerate(inspector.issues, start=1):
            lines.append(f"  {idx}. [{iss.severity}] ({iss.category}) {iss.message} [-{iss.penalty}]")

    lines.append("-" * 60)
    lines.append(f"Уровень точности: {level.lower()}")
    lines.append("=" * 60)
    return "\n".join(lines)


def main() -> int:
    if len(sys.argv) < 3:
        print("Использование: python inspector.py <input.cpp> <output.cpp>", file=sys.stderr)
        return 2

    in_path = Path(sys.argv[1])
    out_path = Path(sys.argv[2])

    if not in_path.exists():
        print(f"Ошибка: файл каркаса не найден: {in_path}", file=sys.stderr)
        return 2
    if not out_path.exists():
        print(f"Ошибка: выходной файл не найден: {out_path}", file=sys.stderr)
        return 2

    input_code = in_path.read_text(encoding="utf-8", errors="replace")
    output_code = out_path.read_text(encoding="utf-8", errors="replace")

    inspector = ForgeQLInspector(input_code, output_code)
    score, level = inspector.run_all_checks()

    in_funcs, _ = parse_declarations(tokenize_cpp(input_code))
    out_funcs, _ = parse_declarations(tokenize_cpp(output_code))
    new_funcs = [fn for fn in out_funcs if fn not in in_funcs]

    report = format_report(inspector, score, level, new_funcs)
    print(report)

    return 0 if level in ("ВЫСОКИЙ", "СРЕДНИЙ") else 1


if __name__ == "__main__":
    sys.exit(main())
