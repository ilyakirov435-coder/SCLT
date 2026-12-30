from __future__ import annotations

import re
from typing import Dict, List, Optional, Set, Tuple

try:
    from langs.genCpp.lang.inspector.cpp_lexer import (
        DSL_MARKER_RE,
        AITaskInfo,
        FuncDecl,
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
except ImportError:
    from cpp_lexer import (  # type: ignore
        DSL_MARKER_RE,
        AITaskInfo,
        FuncDecl,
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


class SCLTInspector:
    def __init__(self, input_code: str, output_code: str, lang: str = "eng"):
        self.input_code = input_code
        self.output_code = output_code
        self.lang = normalize_lang(lang)
        self.issues: List[Issue] = []
        self.innovations: InnovationsReport = InnovationsReport()

    def _msg(self, ru_text: str, eng_text: str) -> str:
        return ru_text if self.lang == "ru" else eng_text

    def _get_line_snippet(self, code: str, line_no: int) -> str:
        lines = code.splitlines()
        if 1 <= line_no <= len(lines):
            return lines[line_no - 1].strip()
        return ""

    def add_issue(self, severity: str, category: str, penalty: int, message: str, line: Optional[int] = None) -> None:
        self.issues.append(Issue(severity=severity, category=category, penalty=penalty, message=message, line=line))

    def _validate_cpp_wellformedness(
        self,
        code: str,
        tokens: List[Token],
        artifact_label_ru: str,
        artifact_label_eng: str,
    ) -> bool:
        """
        Проверяет базовую синтаксическую корректность C++ кода:
        - незавершённые директивы #include
        - несбалансированные скобки {}, (), []
        - повреждённые / оборванные объявления struct / class
        """
        has_syntax_error = False

        # 1. Проверка незавершённых директив #include
        for line_no, line in enumerate(code.splitlines(), start=1):
            stripped = line.strip()
            if re.match(r"^#\s*include\b", stripped) and not re.match(r'^#\s*include\s+[<"][^>"]+[>"]', stripped):
                self.add_issue(
                    "CRITICAL",
                    self._msg("Синтаксическая ошибка C++", "C++ Syntax Error"),
                    45,
                    self._msg(
                        f"Повреждённая или незавершённая директива #include в {artifact_label_ru}: '{stripped}'.",
                        f"Malformed or incomplete #include directive in {artifact_label_eng}: '{stripped}'.",
                    ),
                    line=line_no,
                )
                has_syntax_error = True

        # 2. Проверка баланса скобок {}, (), []
        pairs = {"}": "{", ")": "(", "]": "["}
        stack: List[Tuple[str, int]] = []
        for tok in tokens:
            if tok.value in ("{", "(", "["):
                stack.append((tok.value, tok.line))
            elif tok.value in pairs:
                if not stack or stack[-1][0] != pairs[tok.value]:
                    self.add_issue(
                        "CRITICAL",
                        self._msg("Синтаксическая ошибка C++", "C++ Syntax Error"),
                        45,
                        self._msg(
                            f"Несбалансированная закрывающая скобка '{tok.value}' в {artifact_label_ru}.",
                            f"Unmatched closing bracket '{tok.value}' in {artifact_label_eng}.",
                        ),
                        line=tok.line,
                    )
                    has_syntax_error = True
                else:
                    stack.pop()

        for open_br, open_line in stack:
            self.add_issue(
                "CRITICAL",
                self._msg("Синтаксическая ошибка C++", "C++ Syntax Error"),
                45,
                self._msg(
                    f"Незакрытая скобка '{open_br}' в {artifact_label_ru}.",
                    f"Unclosed bracket '{open_br}' in {artifact_label_eng}.",
                ),
                line=open_line,
            )
            has_syntax_error = True

        # 3. Проверка повреждённых объявлений struct / class (отсутствует имя или открывающая '{')
        n = len(tokens)
        for i, tok in enumerate(tokens):
            if tok.value in ("struct", "class"):
                if i > 0 and tokens[i - 1].value in ("<", ",", "enum"):
                    continue
                if i + 1 >= n or tokens[i + 1].kind != "IDENT":
                    self.add_issue(
                        "CRITICAL",
                        self._msg("Синтаксическая ошибка C++", "C++ Syntax Error"),
                        45,
                        self._msg(
                            f"Повреждённое объявление '{tok.value}' без имени типа в {artifact_label_ru}.",
                            f"Malformed '{tok.value}' declaration without type identifier in {artifact_label_eng}.",
                        ),
                        line=tok.line,
                    )
                    has_syntax_error = True
                    continue

                j = i + 2
                while j < n and tokens[j].value not in ("{", ";"):
                    if tokens[j].value in ("}", "(", ")"):
                        break
                    j += 1
                if j >= n or tokens[j].value not in ("{", ";"):
                    self.add_issue(
                        "CRITICAL",
                        self._msg("Синтаксическая ошибка C++", "C++ Syntax Error"),
                        45,
                        self._msg(
                            f"Оборванное объявление '{tok.value} {tokens[i + 1].value}' (отсутствует '{{' или ';') в {artifact_label_ru}.",
                            f"Truncated '{tok.value} {tokens[i + 1].value}' declaration (missing '{{' or ';') in {artifact_label_eng}.",
                        ),
                        line=tok.line,
                    )
                    has_syntax_error = True

        return not has_syntax_error

    def check_language_and_domain_mismatch(
        self,
        in_tokens: List[Token],
        out_tokens: List[Token],
        in_funcs: Dict[str, FuncDecl],
        out_funcs: Dict[str, FuncDecl],
        in_structs: Dict[str, Tuple[List[Token], int]],
        out_structs: Dict[str, Tuple[List[Token], int]],
    ) -> bool:
        in_has_dsl = bool(DSL_MARKER_RE.search(self.input_code))
        out_has_dsl = bool(DSL_MARKER_RE.search(self.output_code))

        in_cpp_keywords = sum(1 for t in in_tokens if t.kind == "KEYWORD")
        out_cpp_keywords = sum(1 for t in out_tokens if t.kind == "KEYWORD")

        if (
            in_has_dsl != out_has_dsl
            or (in_cpp_keywords == 0 and out_cpp_keywords > 0)
            or (out_cpp_keywords == 0 and in_cpp_keywords > 0)
        ):
            self.add_issue(
                "CRITICAL",
                self._msg("Несовместимость языков", "Language Mismatch"),
                85,
                self._msg(
                    "Сравниваются артефакты разных языков (например, сырой DSL и сгенерированный C++). Инспектор предназначен для сравнения C++ каркаса с итоговым C++ кодом.",
                    "Artifacts of different languages are being compared (e.g., raw DSL vs. generated C++). The inspector expects a C++ skeleton and final C++ output.",
                ),
            )
            return True

        in_ok = self._validate_cpp_wellformedness(
            self.input_code, in_tokens, "исходном каркасе", "input skeleton"
        )
        out_ok = self._validate_cpp_wellformedness(
            self.output_code, out_tokens, "итоговом коде", "output code"
        )
        if not in_ok or not out_ok:
            return True

        if not in_funcs and not in_structs and not extract_ai_tasks(self.input_code):
            self.add_issue(
                "CRITICAL",
                self._msg("Некорректный каркас", "Invalid Skeleton"),
                85,
                self._msg(
                    "Во входном файле не найдены C++ функции, структуры или маркеры [AI_TASK]. Невозможно подтвердить выполнение задачи.",
                    "No C++ functions, structs, or [AI_TASK] markers found in the input skeleton. Task completion cannot be verified.",
                ),
            )
            return True

        in_symbols = set(in_funcs.keys()) | set(in_structs.keys())
        out_symbols = set(out_funcs.keys()) | set(out_structs.keys())
        if in_symbols and not (in_symbols & out_symbols):
            self.add_issue(
                "CRITICAL",
                self._msg("Полное расхождение структуры", "Complete Structural Mismatch"),
                80,
                self._msg(
                    "В итоговом коде не найдено ни одной функции или структуры из исходного каркаса.",
                    "None of the functions or structs from the input skeleton were found in the output code.",
                ),
            )
            return True

        return False

    def check_duplicate_declarations(
        self,
        in_dup_funcs: List[Tuple[str, int]],
        in_dup_structs: List[Tuple[str, int]],
        out_dup_funcs: List[Tuple[str, int]],
        out_dup_structs: List[Tuple[str, int]],
    ) -> None:
        for fn_name, line_no in in_dup_funcs:
            self.add_issue(
                "CRITICAL",
                self._msg("Дублирование объявлений", "Duplicate Declaration"),
                40,
                self._msg(
                    f"В исходном каркасе обнаружено повторное определение функции '{fn_name}'.",
                    f"Duplicate definition of function '{fn_name}' detected in input skeleton.",
                ),
                line=line_no,
            )

        for s_name, line_no in in_dup_structs:
            self.add_issue(
                "CRITICAL",
                self._msg("Дублирование объявлений", "Duplicate Declaration"),
                40,
                self._msg(
                    f"В исходном каркасе обнаружено повторное определение структуры/класса '{s_name}'.",
                    f"Duplicate definition of struct/class '{s_name}' detected in input skeleton.",
                ),
                line=line_no,
            )

        for fn_name, line_no in out_dup_funcs:
            self.add_issue(
                "CRITICAL",
                self._msg("Дублирование объявлений", "Duplicate Declaration"),
                40,
                self._msg(
                    f"В итоговом коде обнаружено повторное определение функции '{fn_name}' (ошибка переопределения C++).",
                    f"Duplicate definition of function '{fn_name}' detected in output code (C++ redefinition error).",
                ),
                line=line_no,
            )

        for s_name, line_no in out_dup_structs:
            self.add_issue(
                "CRITICAL",
                self._msg("Дублирование объявлений", "Duplicate Declaration"),
                40,
                self._msg(
                    f"В итоговом коде обнаружено повторное определение структуры/класса '{s_name}' (ошибка переопределения C++).",
                    f"Duplicate definition of struct/class '{s_name}' detected in output code (C++ redefinition error).",
                ),
                line=line_no,
            )

    def check_top_level_code(self, in_tokens: List[Token], out_tokens: List[Token]) -> None:
        """
        Проверяет инструкции на глобальном (вне функций и структур) уровне:
        1. Удалённые/изменённые глобальные конструкции каркаса -> CRITICAL (-25 pts)
        2. Несанкционированные глобальные инструкции (например, h = 1; s = 2121; вне функций) -> WARNING (-10 pts за каждую),
           что снижает балл до уровня СРЕДНИЙ/MEDIUM и фиксируется в логе.
        """
        in_stmts = extract_top_level_statements(in_tokens)
        out_stmts = extract_top_level_statements(out_tokens)

        in_vals_list = [vals for _, vals in in_stmts]
        out_vals_list = [vals for _, vals in out_stmts]

        for line_no, vals in in_stmts:
            if vals not in out_vals_list:
                snippet = self._get_line_snippet(self.input_code, line_no) or " ".join(vals)
                self.add_issue(
                    "CRITICAL",
                    self._msg("Глобальный контекст", "Global Scope"),
                    25,
                    self._msg(
                        f"Удалена или изменена глобальная конструкция каркаса: '{snippet}'.",
                        f"Global skeleton statement removed or modified: '{snippet}'.",
                    ),
                    line=line_no,
                )

        for line_no, vals in out_stmts:
            if vals not in in_vals_list:
                snippet = self._get_line_snippet(self.output_code, line_no) or " ".join(vals)
                self.add_issue(
                    "WARNING",
                    self._msg("Глобальный код вне функций", "Top-Level Global Code"),
                    10,
                    self._msg(
                        f"Несанкционированная инструкция на глобальном уровне (вне функций/структур): '{snippet}'.",
                        f"Unauthorized top-level statement outside functions/structs: '{snippet}'.",
                    ),
                    line=line_no,
                )

    def check_includes(self) -> None:
        in_inc = extract_includes(self.input_code)
        out_inc = extract_includes(self.output_code)

        for inc, line_no in sorted(in_inc.items(), key=lambda x: x[1]):
            if inc not in out_inc:
                self.add_issue(
                    "CRITICAL",
                    self._msg("Заголовки", "Headers"),
                    20,
                    self._msg(
                        f"Удалён обязательный заголовок из каркаса: #include {inc}",
                        f"Required skeleton header removed: #include {inc}",
                    ),
                    line=line_no,
                )

        for inc, line_no in sorted(out_inc.items(), key=lambda x: x[1]):
            if inc not in in_inc:
                tag = self._msg("заголовок", "header")
                self.innovations.add(line_no, tag, f"#include {inc}")
                self.add_issue(
                    "WARNING",
                    self._msg("Заголовки", "Headers"),
                    5,
                    self._msg(
                        f"Добавлен сторонний заголовок, отсутствующий в каркасе: #include {inc}",
                        f"Extra header added that is not in the skeleton: #include {inc}",
                    ),
                    line=line_no,
                )

    def check_forbidden_constructs(self, out_tokens: List[Token]) -> None:
        for idx, tok in enumerate(out_tokens):
            if tok.value == "goto":
                self.add_issue(
                    "CRITICAL",
                    self._msg("Безопасность", "Safety"),
                    25,
                    self._msg(
                        "Обнаружен оператор goto.",
                        "Forbidden 'goto' statement detected.",
                    ),
                    line=tok.line,
                )

            if (
                tok.value in ("malloc", "calloc", "realloc", "free")
                and idx + 1 < len(out_tokens)
                and out_tokens[idx + 1].value == "("
            ):
                self.add_issue(
                    "CRITICAL",
                    self._msg("Память (C-style)", "Memory (C-style)"),
                    25,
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
                    30,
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
        in_structs: Dict[str, Tuple[List[Token], int]],
        out_structs: Dict[str, Tuple[List[Token], int]],
    ) -> None:
        # 1. Структуры данных: потеря/изменение обязательных полей -> CRITICAL; добавление новых -> ИНФО
        for s_name, (in_s_toks, in_s_line) in in_structs.items():
            if s_name not in out_structs:
                self.add_issue(
                    "CRITICAL",
                    self._msg("Структура данных", "Data Structure"),
                    35,
                    self._msg(
                        f"Удалена базовая структура '{s_name}' из каркаса.",
                        f"Base struct '{s_name}' from skeleton was removed.",
                    ),
                    line=in_s_line,
                )
                continue

            out_s_toks, out_s_line = out_structs[s_name]
            in_fields = extract_struct_fields(in_s_toks)
            out_fields = extract_struct_fields(out_s_toks)

            if in_fields and out_fields:
                for f_name, (f_decl, f_line) in in_fields.items():
                    if f_name not in out_fields:
                        self.add_issue(
                            "CRITICAL",
                            self._msg("Потерянное поле структуры", "Lost Struct Field"),
                            30,
                            self._msg(
                                f"В структуре '{s_name}' потеряно обязательное поле '{f_name}'.",
                                f"Required field '{f_name}' was lost in struct '{s_name}'.",
                            ),
                            line=f_line,
                        )
                    elif out_fields[f_name][0] != f_decl:
                        self.add_issue(
                            "CRITICAL",
                            self._msg("Структура данных", "Data Structure"),
                            25,
                            self._msg(
                                f"Изменено объявление поля '{f_name}' в структуре '{s_name}'.",
                                f"Declaration of field '{f_name}' in struct '{s_name}' was modified.",
                            ),
                            line=out_fields[f_name][1],
                        )

                for f_name, (_, f_line) in sorted(out_fields.items(), key=lambda x: x[1][1]):
                    if f_name not in in_fields:
                        tag = self._msg(f"поле структуры {s_name}", f"struct field {s_name}")
                        snippet = self._get_line_snippet(self.output_code, f_line) or f_name
                        self.innovations.add(f_line, tag, snippet)
            else:
                in_vals = [t.value for t in in_s_toks]
                out_vals = [t.value for t in out_s_toks]
                if out_vals != in_vals:
                    self.add_issue(
                        "CRITICAL",
                        self._msg("Структура данных", "Data Structure"),
                        25,
                        self._msg(
                            f"Изменены поля структуры '{s_name}'.",
                            f"Fields of struct '{s_name}' were modified.",
                        ),
                        line=out_s_line,
                    )

        for s_name, (_, s_line) in sorted(out_structs.items(), key=lambda x: x[1][1]):
            if s_name not in in_structs:
                tag = self._msg("новая структура", "new struct")
                snippet = self._get_line_snippet(self.output_code, s_line) or f"struct {s_name}"
                self.innovations.add(s_line, tag, snippet)

        # 2. Функции и переменные: потеря -> CRITICAL; создание новых -> ИНФО
        for fn_name, in_fn in in_funcs.items():
            if fn_name not in out_funcs:
                self.add_issue(
                    "CRITICAL",
                    self._msg("Неперенесённая функция", "Missing Function"),
                    40,
                    self._msg(
                        f"Функция '{fn_name}' из каркаса не перенесена, удалена или переименована.",
                        f"Skeleton function '{fn_name}' was not transferred, removed, or renamed.",
                    ),
                    line=in_fn.start_line,
                )
                continue

            out_fn = out_funcs[fn_name]
            if in_fn.header_tokens != out_fn.header_tokens:
                self.add_issue(
                    "CRITICAL",
                    self._msg("Сигнатура функции", "Function Signature"),
                    30,
                    self._msg(
                        f"Изменена сигнатура функции '{fn_name}': ожидалось '{' '.join(in_fn.header_tokens)}', получено '{' '.join(out_fn.header_tokens)}'.",
                        f"Signature of function '{fn_name}' changed: expected '{' '.join(in_fn.header_tokens)}', got '{' '.join(out_fn.header_tokens)}'.",
                    ),
                    line=out_fn.start_line,
                )

            missing_vars = sorted(in_fn.local_vars - out_fn.local_vars)
            for m_var in missing_vars:
                self.add_issue(
                    "CRITICAL",
                    self._msg("Потерянная переменная", "Lost Variable"),
                    25,
                    self._msg(
                        f"В функции '{fn_name}' потеряна переменная/параметр каркаса '{m_var}'.",
                        f"Skeleton variable/parameter '{m_var}' was lost inside function '{fn_name}'.",
                    ),
                    line=out_fn.start_line,
                )

            out_var_lines = extract_declared_vars(out_fn.body_tokens)
            for v_name, v_line in sorted(out_var_lines.items(), key=lambda x: x[1]):
                if v_name not in in_fn.local_vars:
                    tag = self._msg(f"переменная в {fn_name}()", f"var in {fn_name}()")
                    snippet = self._get_line_snippet(self.output_code, v_line) or v_name
                    self.innovations.add(v_line, tag, snippet)

            in_segs = extract_skeleton_segments(in_fn.body_tokens)
            ok, missing_seg = is_subsequence_of_segments(in_segs, out_fn.body_tokens)
            if not ok and missing_seg is not None:
                snippet = " ".join(missing_seg[:10])
                self.add_issue(
                    "CRITICAL",
                    self._msg("Целостность каркаса", "Skeleton Integrity"),
                    25,
                    self._msg(
                        f"Внутри '{fn_name}' удалена или изменена исходная конструкция каркаса: '{snippet}'.",
                        f"Original skeleton construct removed or modified inside '{fn_name}': '{snippet}'.",
                    ),
                    line=out_fn.start_line,
                )

        for fn_name, out_fn in sorted(out_funcs.items(), key=lambda x: x[1].start_line):
            if fn_name not in in_funcs:
                tag = self._msg("новая функция", "new function")
                snippet = self._get_line_snippet(self.output_code, out_fn.start_line) or fn_name
                self.innovations.add(out_fn.start_line, tag, snippet)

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
                        30,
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
                            30,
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
                                35,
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
                                25,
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
                        30,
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
                        35,
                        self._msg(
                            f"В '{fn_name}' переменная '{take_var}' освобождается {cnt} раз(а) — риск Double-Free.",
                            f"Variable '{take_var}' is freed {cnt} time(s) in '{fn_name}' — Double-Free risk.",
                        ),
                        line=out_fn.start_line,
                    )

    def _find_skeleton_tail_line(self, task: AITaskInfo, in_fn: FuncDecl, out_fn: FuncDecl) -> int:
        in_after_toks = [t for t in in_fn.body_tokens if t.line > task.line]
        if not in_after_toks:
            return out_fn.end_line

        in_segs = extract_skeleton_segments(in_after_toks)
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

    def _extract_task_code_tokens(
        self,
        in_t: AITaskInfo,
        matched_out: AITaskInfo,
        in_fn: FuncDecl,
        out_fn: FuncDecl,
        out_tasks_by_fn: Dict[Optional[str], List[AITaskInfo]],
    ) -> List[Token]:
        upper_line = self._find_skeleton_tail_line(in_t, in_fn, out_fn)

        for sibling in out_tasks_by_fn.get(out_fn.name, []):
            if sibling.line > matched_out.line:
                upper_line = min(upper_line, sibling.line)
                break

        collected: List[Token] = []

        for t in out_fn.body_tokens:
            if matched_out.line < t.line < upper_line:
                collected.append(t)

        if not collected:
            prev_boundary = in_fn.start_line
            for sibling in out_tasks_by_fn.get(out_fn.name, []):
                if sibling.line < matched_out.line:
                    prev_boundary = max(prev_boundary, sibling.line)

            in_before_vals = [t.value for t in in_fn.body_tokens if prev_boundary < t.line < in_t.line]
            out_before_toks = [t for t in out_fn.body_tokens if prev_boundary < t.line < matched_out.line]

            if len(out_before_toks) > len(in_before_vals):
                idx_in = 0
                for t in out_before_toks:
                    if idx_in < len(in_before_vals) and t.value == in_before_vals[idx_in]:
                        idx_in += 1
                    else:
                        collected.append(t)

        if not collected and len(out_fn.body_tokens) > len(in_fn.body_tokens):
            in_vals = [t.value for t in in_fn.body_tokens]
            idx_in = 0
            diff_toks: List[Token] = []
            for t in out_fn.body_tokens:
                if idx_in < len(in_vals) and t.value == in_vals[idx_in]:
                    idx_in += 1
                else:
                    diff_toks.append(t)
            if diff_toks:
                collected = diff_toks

        return collected

    def check_ai_tasks_completion(
        self,
        in_funcs: Dict[str, FuncDecl],
        out_funcs: Dict[str, FuncDecl],
    ) -> Tuple[int, int]:
        in_tasks = extract_ai_tasks(self.input_code, in_funcs)
        out_tasks = extract_ai_tasks(self.output_code, out_funcs)

        if not in_tasks:
            return 0, 0

        out_raw_set = {t.raw_text for t in out_tasks}
        missing_markers = [t for t in in_tasks if t.raw_text not in out_raw_set]
        if missing_markers:
            for mt in missing_markers:
                self.add_issue(
                    "CRITICAL",
                    self._msg("Целостность маркеров", "Marker Integrity"),
                    25,
                    self._msg(
                        f"Удалён или изменён маркер задачи: {mt.raw_text}",
                        f"Task marker removed or altered: {mt.raw_text}",
                    ),
                    line=mt.line,
                )

        out_tasks_by_fn: Dict[Optional[str], List[AITaskInfo]] = {}
        for ot in out_tasks:
            out_tasks_by_fn.setdefault(ot.func_name, []).append(ot)

        used_out_indices: Set[int] = set()
        unimplemented: List[AITaskInfo] = []
        unused_var_tasks: List[AITaskInfo] = []
        completed_count = 0

        for in_t in in_tasks:
            matched_out: Optional[AITaskInfo] = None
            for idx, out_t in enumerate(out_tasks):
                if idx not in used_out_indices and out_t.raw_text == in_t.raw_text:
                    used_out_indices.add(idx)
                    matched_out = out_t
                    break

            if matched_out is None:
                if in_t.func_name and in_t.func_name in in_funcs and in_t.func_name in out_funcs:
                    in_fn = in_funcs[in_t.func_name]
                    out_fn = out_funcs[in_t.func_name]
                    in_vals = [t.value for t in in_fn.body_tokens]
                    diff_toks = [t for t in out_fn.body_tokens if t.value not in in_vals]
                    meaningful = strip_trivial_stubs(
                        diff_toks,
                        {in_t.var_name} if in_t.var_name else set(),
                    )
                    if meaningful:
                        completed_count += 1
                    else:
                        unimplemented.append(in_t)
                else:
                    unimplemented.append(in_t)
                continue

            fn_name = matched_out.func_name
            if not fn_name or fn_name not in out_funcs or fn_name not in in_funcs:
                next_line = len(self.output_code.splitlines()) + 1
                for other_t in out_tasks:
                    if other_t.line > matched_out.line:
                        next_line = other_t.line
                        break
                slice_code = "\n".join(self.output_code.splitlines()[matched_out.line : next_line - 1])
                slice_toks = strip_trivial_stubs(tokenize_cpp(slice_code), set())
                if not slice_toks:
                    unimplemented.append(matched_out)
                else:
                    completed_count += 1
                    if matched_out.var_name and not any(
                        t.kind == "IDENT" and t.value == matched_out.var_name for t in slice_toks
                    ):
                        unused_var_tasks.append(matched_out)
                continue

            out_fn = out_funcs[fn_name]
            in_fn = in_funcs[fn_name]

            task_toks = self._extract_task_code_tokens(in_t, matched_out, in_fn, out_fn, out_tasks_by_fn)
            meaningful_toks = strip_trivial_stubs(
                task_toks,
                {matched_out.var_name} if matched_out.var_name else set(),
            )

            if not meaningful_toks:
                unimplemented.append(matched_out)
                continue

            completed_count += 1

            if matched_out.var_name:
                uses_var = any(
                    t.kind == "IDENT" and t.value == matched_out.var_name
                    for t in meaningful_toks
                )
                if not uses_var:
                    unused_var_tasks.append(matched_out)

            if matched_out.kind == "AC":
                has_return = any(t.value == "return" for t in meaningful_toks)
                if not has_return:
                    self.add_issue(
                        "CRITICAL",
                        self._msg("Логика условия (AC)", "Condition Logic (AC)"),
                        20,
                        self._msg(
                            f"В условии AC '{matched_out.abstract_name}' (шаг [{matched_out.key}]) отсутствует оператор return.",
                            f"AC condition '{matched_out.abstract_name}' (step [{matched_out.key}]) has no 'return' statement.",
                        ),
                        line=matched_out.line,
                    )

        if unimplemented:
            per_task_penalty = max(30, round(60 / len(in_tasks)))
            for ut in unimplemented:
                label = f"[{ut.key}]" if ut.key else ut.description
                self.add_issue(
                    "CRITICAL",
                    self._msg("Невыполненный AI_TASK", "Unimplemented AI_TASK"),
                    per_task_penalty,
                    self._msg(
                        f"Задача [AI_TASK] {label} не выполнена (отсутствует содержательная реализация).",
                        f"[AI_TASK] {label} is not implemented (no meaningful implementation found).",
                    ),
                    line=ut.line,
                )

        for uvt in unused_var_tasks:
            label = f"[{uvt.key}]" if uvt.key else uvt.description
            self.add_issue(
                "CRITICAL",
                self._msg("Потерянный аргумент задачи", "Lost Task Argument"),
                20,
                self._msg(
                    f"В реализации задачи {label} не используется обязательная переменная '<{uvt.var_name}>'.",
                    f"Implementation of task {label} does not use required variable '<{uvt.var_name}>'.",
                ),
                line=uvt.line,
            )

        return len(in_tasks), completed_count

    def run_all_checks(self) -> Tuple[int, str]:
        self.issues.clear()
        self.innovations = InnovationsReport()

        in_tokens = tokenize_cpp(self.input_code)
        out_tokens = tokenize_cpp(self.output_code)

        in_dup_funcs: List[Tuple[str, int]] = []
        in_dup_structs: List[Tuple[str, int]] = []
        out_dup_funcs: List[Tuple[str, int]] = []
        out_dup_structs: List[Tuple[str, int]] = []

        in_funcs, in_structs = parse_declarations(in_tokens, in_dup_funcs, in_dup_structs)
        out_funcs, out_structs = parse_declarations(out_tokens, out_dup_funcs, out_dup_structs)

        # Шаг 1: проверка совместимости языков, синтаксической целостности и базовой структуры
        if self.check_language_and_domain_mismatch(
            in_tokens, out_tokens, in_funcs, out_funcs, in_structs, out_structs
        ):
            total_penalty = sum(iss.penalty for iss in self.issues)
            score = max(0, 100 - total_penalty)
            level = "НИЗКИЙ" if self.lang == "ru" else "LOW"
            return score, level

        attach_memory_rules(self.input_code, in_funcs)

        self.check_duplicate_declarations(in_dup_funcs, in_dup_structs, out_dup_funcs, out_dup_structs)
        self.check_top_level_code(in_tokens, out_tokens)
        self.check_includes()
        self.check_forbidden_constructs(out_tokens)
        self.check_structure_and_signatures(in_funcs, out_funcs, in_structs, out_structs)
        self.check_memory_ownership(in_funcs, out_funcs)
        total_tasks, completed_tasks = self.check_ai_tasks_completion(in_funcs, out_funcs)

        if total_tasks > 0:
            completion_ratio = completed_tasks / total_tasks
            base_score = round(100 * completion_ratio)
        else:
            base_score = 100

        non_completion_penalties = sum(
            iss.penalty
            for iss in self.issues
            if iss.category not in ("Невыполненный AI_TASK", "Unimplemented AI_TASK")
        )
        score = max(0, base_score - non_completion_penalties)

        has_critical = any(iss.severity == "CRITICAL" for iss in self.issues)
        if score >= 85 and not has_critical:
            level = "ВЫСОКИЙ" if self.lang == "ru" else "HIGH"
        elif score >= 60 and not has_critical:
            level = "СРЕДНИЙ" if self.lang == "ru" else "MEDIUM"
        else:
            level = "НИЗКИЙ" if self.lang == "ru" else "LOW"

        return score, level