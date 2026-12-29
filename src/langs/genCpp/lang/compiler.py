from __future__ import annotations

import re
from typing import Callable, Dict, List, Optional, Set, Tuple

try:
    from langs.genCpp.log import msg, normalize_lang, register_messages
except ImportError:
    def normalize_lang(lang: Optional[str]) -> str:
        if not lang:
            return "eng"
        val = lang.strip().lower()
        return "ru" if val in ("ru", "rus", "russian") else "eng"

    def register_messages(extra: Dict[str, Dict[str, str]]) -> None:
        pass

    def msg(lang: str, key: str, **kwargs) -> str:
        return key.format(**kwargs) if kwargs else key


register_messages(
    {
        "ru": {
            "gen_ctx_flag": "{indent}// [AI_TASK: контекстный флаг '{flag}' - привязать к состоянию]",
            "gen_mem_take": "    // [MEMORY_RULE: ПРАВО ВЛАДЕНИЯ (take) передано для: {params} - ОБЯЗАТЕЛЬНО освободить через delete / delete[] / close!]",
            "gen_mem_borrow": "    // [MEMORY_RULE: ТОЛЬКО ЧТЕНИЕ / ЗАИМСТВОВАНИЕ для: {params} - НЕ вызывать delete/free!]",
            "gen_free_abstract": "{indent}// [SCLT: {kind} '{name}' освобождена]",
        },
        "eng": {
            "gen_ctx_flag": "{indent}// [AI_TASK: context flag '{flag}' - bind to state]",
            "gen_mem_take": "    // [MEMORY_RULE: OWNERSHIP (take) transferred for: {params} - MUST be freed via delete / delete[] / close!]",
            "gen_mem_borrow": "    // [MEMORY_RULE: READ-ONLY / BORROWED for: {params} - DO NOT call delete/free!]",
            "gen_free_abstract": "{indent}// [SCLT: {kind} '{name}' freed]",
        },
    }
)

BUILTIN_FUNCS: Dict[str, Tuple[str, str, str]] = {
    "pow": ("std::pow", "<cmath>", "double"),
    "sqrt": ("std::sqrt", "<cmath>", "double"),
    "cbrt": ("std::cbrt", "<cmath>", "double"),
    "hypot": ("std::hypot", "<cmath>", "double"),
    "exp": ("std::exp", "<cmath>", "double"),
    "exp2": ("std::exp2", "<cmath>", "double"),
    "log": ("std::log", "<cmath>", "double"),
    "log10": ("std::log10", "<cmath>", "double"),
    "log2": ("std::log2", "<cmath>", "double"),
    "abs": ("std::abs", "<cmath>", "double"),
    "fmod": ("std::fmod", "<cmath>", "double"),
    "ceil": ("std::ceil", "<cmath>", "double"),
    "floor": ("std::floor", "<cmath>", "double"),
    "round": ("std::round", "<cmath>", "double"),
    "trunc": ("std::trunc", "<cmath>", "double"),
    "fma": ("std::fma", "<cmath>", "double"),
    "gcd": ("std::gcd", "<numeric>", "int"),
    "lcm": ("std::lcm", "<numeric>", "int"),
    "clamp": ("std::clamp", "<algorithm>", "auto"),
}

FILE_HELPERS: Dict[str, Tuple[str, List[str], str]] = {
    "read_file": ("sclt_read_file", ["<fstream>", "<sstream>", "<string>"], "std::string"),
    "read_lines": ("sclt_read_lines", ["<fstream>", "<string>", "<vector>"], "std::vector<std::string>"),
    "write_file": ("sclt_write_file", ["<fstream>", "<string>"], "bool"),
    "append_file": ("sclt_append_file", ["<fstream>", "<string>"], "bool"),
    "file_exists": ("sclt_file_exists", ["<filesystem>", "<string>"], "bool"),
    "find_files": ("sclt_find_files", ["<filesystem>", "<string>", "<vector>"], "std::vector<std::string>"),
    "contains": ("sclt_contains", ["<algorithm>", "<string>"], "bool"),
    "read_line": ("sclt_read_line", ["<fstream>", "<string>"], "std::string"),
    "write": ("sclt_write", ["<fstream>", "<string>"], "void"),
}


class CppGenerator:
    def __init__(self, lang: str = "eng") -> None:
        self.lang: str = normalize_lang(lang)
        self.reset()

    def reset(self) -> None:
        self.needs_vec2: bool = False
        self.needs_vec3: bool = False
        self.needs_input_helper: bool = False
        self.used_file_helpers: Set[str] = set()
        self.auto_includes: Set[str] = set()
        self.custom_includes: List[str] = []
        self.import_markers: List[str] = []

    def int_type(self) -> str:
        return "int"

    def float_type(self) -> str:
        return "double"

    def bool_type(self) -> str:
        return "bool"

    def string_type(self) -> str:
        return "std::string"

    def auto_type(self) -> str:
        return "auto"

    def merge_from(self, other: "CppGenerator") -> None:
        self.auto_includes.update(other.auto_includes)
        self.used_file_helpers.update(other.used_file_helpers)
        for inc in other.custom_includes:
            if inc not in self.custom_includes:
                self.custom_includes.append(inc)
        for mark in other.import_markers:
            if mark not in self.import_markers:
                self.import_markers.append(mark)
        if other.needs_vec2:
            self.needs_vec2 = True
        if other.needs_vec3:
            self.needs_vec3 = True
        if other.needs_input_helper:
            self.needs_input_helper = True

    def add_custom_include(self, path_or_name: str, system: bool = True) -> None:
        inc_str = f"#include <{path_or_name}>" if system else f'#include "{path_or_name}"'
        if inc_str not in self.custom_includes:
            self.custom_includes.append(inc_str)

    def add_import_marker(self, module_name: str) -> None:
        marker = f"// [SCLT_IMPORT: {module_name}]"
        if marker not in self.import_markers:
            self.import_markers.append(marker)

    def add_from_import_marker(self, module_name: str, items: List[str]) -> None:
        marker = f"// [SCLT_FROM: {module_name} | {', '.join(items)}]"
        if marker not in self.import_markers:
            self.import_markers.append(marker)

    def _activate_file_helper(self, raw_fn: str) -> Tuple[str, str]:
        cpp_fn, headers, ret_type = FILE_HELPERS[raw_fn]
        self.used_file_helpers.add(raw_fn)
        for h in headers:
            self.auto_includes.add(h)
        return cpp_fn, ret_type

    def format_ai_expr(self, prompt_text: str) -> Tuple[str, str]:
        return f"/* [AI_EVAL: {prompt_text}] */ 0", "int"

    def format_vec2(self, args: List[str]) -> Tuple[str, str]:
        self.needs_vec2 = True
        x, y = args[0], args[1]
        return f"Vec2{{static_cast<double>({x}), static_cast<double>({y})}}", "Vec2"

    def format_vec3(self, args: List[str]) -> Tuple[str, str]:
        self.needs_vec3 = True
        x, y = args[0], args[1]
        z = args[2] if len(args) > 2 else "0.0"
        return (
            f"Vec3{{static_cast<double>({x}), static_cast<double>({y}), static_cast<double>({z})}}",
            "Vec3",
        )

    def format_list(self, items: List[str], elem_type: str = "auto") -> Tuple[str, str]:
        self.auto_includes.add("<vector>")
        cpp_elem = elem_type if elem_type != "auto" else "auto"
        return f"std::vector<{cpp_elem}>{{{', '.join(items)}}}", f"std::vector<{cpp_elem}>"

    def format_string(self, inner: str) -> Tuple[str, str]:
        self.auto_includes.add("<string>")
        return f'"{inner}"', "std::string"

    def format_bool(self, val: str) -> Tuple[str, str]:
        return val, "bool"

    def format_int(self, val: str) -> Tuple[str, str]:
        return val, "int"

    def format_float(self, val: str) -> Tuple[str, str]:
        return val, "double"

    def format_negative_number(self, num: str) -> Tuple[str, str]:
        t = "double" if "." in num else "int"
        return f"-({num})", t

    def format_call(self, raw_fn: str, target_fn: str, formatted_args: List[str]) -> Tuple[str, str]:
        if raw_fn == "input":
            self.auto_includes.add("<iostream>")
            self.auto_includes.add("<string>")
            self.needs_input_helper = True
            return f"sclt_input({', '.join(formatted_args)})", "std::string"

        if raw_fn in FILE_HELPERS:
            cpp_fn, ret_type = self._activate_file_helper(raw_fn)
            return f"{cpp_fn}({', '.join(formatted_args)})", ret_type

        if raw_fn in BUILTIN_FUNCS:
            cpp_fn, header, ret_type = BUILTIN_FUNCS[raw_fn]
            self.auto_includes.add(header)
            return f"{cpp_fn}({', '.join(formatted_args)})", ret_type

        return f"{target_fn}({', '.join(formatted_args)})", "auto"

    def format_binary_expr(self, expr: str, sanitize_fn: Callable[[str], str]) -> Tuple[str, str]:
        def replace_builtin(m_call):
            fn_name = m_call.group(1)
            if fn_name == "input":
                self.auto_includes.add("<iostream>")
                self.auto_includes.add("<string>")
                self.needs_input_helper = True
                return "sclt_input("
            if fn_name in FILE_HELPERS:
                cpp_fn, _ = self._activate_file_helper(fn_name)
                return f"{cpp_fn}("
            if fn_name in BUILTIN_FUNCS:
                cpp_fn, header, _ = BUILTIN_FUNCS[fn_name]
                self.auto_includes.add(header)
                return f"{cpp_fn}("
            return f"{sanitize_fn(fn_name)}("

        transformed = re.sub(r"\b([A-Za-z_][A-Za-z0-9_-]*)\s*\(", replace_builtin, expr)
        return transformed, "auto"

    def emit_ai_step(self, indent: str, key: str, desc: str, var_name: str) -> str:
        if var_name:
            return f"{indent}// [AI_TASK: [{key}] {desc} <{var_name}>]"
        return f"{indent}// [AI_TASK: [{key}] {desc}]"

    def emit_ai_context(self, indent: str, context_text: str) -> str:
        return f"{indent}// [AI_CONTEXT: {context_text}]"

    def emit_ai_task(self, indent: str, task_text: str, target_var: str = "") -> str:
        if target_var:
            return f"{indent}// [AI_TASK: {task_text} -> <{target_var}>]"
        return f"{indent}// [AI_TASK: {task_text}]"

    def emit_return(self, indent: str, expr: Optional[str]) -> str:
        return f"{indent}return {expr};" if expr else f"{indent}return;"

    def emit_break(self, indent: str) -> str:
        return f"{indent}break;"

    def emit_continue(self, indent: str) -> str:
        return f"{indent}continue;"

    def emit_const_decl(self, indent: str, type_name: str, var_name: str, rhs: str) -> str:
        if type_name == "std::string":
            self.auto_includes.add("<string_view>")
            return f"{indent}constexpr std::string_view {var_name} = {rhs};"
        cpp_t = type_name if type_name not in ("", "auto") else "auto"
        return f"{indent}constexpr {cpp_t} {var_name} = {rhs};"

    def emit_stack_array_fill(
        self, indent: str, var_name: str, elem_type: str, size_code: str, fill_expr: str
    ) -> List[str]:
        self.auto_includes.add("<array>")
        return [
            f"{indent}std::array<{elem_type}, {size_code}> {var_name};",
            f"{indent}{var_name}.fill({fill_expr});",
        ]

    def emit_stack_array_list(
        self, indent: str, var_name: str, elem_type: str, size_code: str, items: List[str]
    ) -> str:
        self.auto_includes.add("<array>")
        return f"{indent}std::array<{elem_type}, {size_code}> {var_name}{{{', '.join(items)}}};"

    def emit_alloc_array(self, indent: str, var_name: str, type_name: str, size_code: str) -> Tuple[str, str]:
        return f"{indent}{type_name}* {var_name} = new {type_name}[{size_code}];", f"{type_name}*"

    def emit_alloc_obj(self, indent: str, var_name: str, type_name: str, args: List[str]) -> Tuple[str, str]:
        return f"{indent}{type_name}* {var_name} = new {type_name}({', '.join(args)});", f"{type_name}*"

    def emit_alloc_value(self, indent: str, var_name: str, type_name: str, rhs_code: str) -> Tuple[str, str]:
        cpp_t = type_name if type_name not in ("", "auto") else "auto"
        return f"{indent}auto* {var_name} = new {cpp_t}({rhs_code});", f"{cpp_t}*"

    def emit_alloc_file(self, indent: str, var_name: str, path_code: str, mode_str: str) -> Tuple[str, str]:
        self.auto_includes.add("<fstream>")
        self.auto_includes.add("<string>")
        mode = mode_str.strip().strip('"').strip("'").lower()
        if mode == "w":
            open_flags = "std::ios::out | std::ios::trunc"
        elif mode == "a":
            open_flags = "std::ios::out | std::ios::app"
        elif mode in ("rw", "r+", "w+"):
            open_flags = "std::ios::in | std::ios::out"
        else:
            open_flags = "std::ios::in"
        return f"{indent}std::fstream {var_name}({path_code}, {open_flags});", "std::fstream"

    def emit_free(
        self, indent: str, var_name: str, is_array: bool, elem_type: str = ""
    ) -> List[str]:
        if elem_type == "file":
            return [
                f"{indent}if ({var_name}.is_open()) {var_name}.close();",
            ]
        del_op = "delete[]" if is_array else "delete"
        return [
            f"{indent}{del_op} {var_name};",
            f"{indent}{var_name} = nullptr;",
        ]

    def emit_free_abstract(self, indent: str, kind: str, raw_name: str) -> str:
        return msg(self.lang, "gen_free_abstract", indent=indent, kind=kind, name=raw_name)

    def emit_if_open(self, indent: str, cond: str) -> str:
        if cond.startswith("(") and cond.endswith(")"):
            return f"{indent}if {cond} {{"
        return f"{indent}if ({cond}) {{"

    def emit_elif_open(self, indent: str, cond: str) -> str:
        if cond.startswith("(") and cond.endswith(")"):
            return f"{indent}else if {cond} {{"
        return f"{indent}else if ({cond}) {{"

    def emit_else_open(self, indent: str) -> str:
        return f"{indent}else {{"

    def emit_while_open(self, indent: str, cond: str) -> str:
        if cond.startswith("(") and cond.endswith(")"):
            return f"{indent}while {cond} {{"
        return f"{indent}while ({cond}) {{"

    def emit_for_range_open(
        self, indent: str, loop_var: str, start: str, stop: str, step: Optional[str]
    ) -> str:
        if step is None:
            return f"{indent}for (int {loop_var} = {start}; {loop_var} < {stop}; ++{loop_var}) {{"
        if step.startswith("-"):
            return f"{indent}for (int {loop_var} = {start}; {loop_var} > {stop}; {loop_var} += {step}) {{"
        return f"{indent}for (int {loop_var} = {start}; {loop_var} < {stop}; {loop_var} += {step}) {{"

    def emit_for_each_open(self, indent: str, loop_var: str, iterable_code: str) -> str:
        return f"{indent}for (const auto& {loop_var} : {iterable_code}) {{"

    def emit_block_close(self, indent: str) -> str:
        return f"{indent}}}"

    def emit_standalone_call(self, indent: str, expr_code: str) -> str:
        return f"{indent}{expr_code};"

    def emit_print(self, indent: str, parts: List[str]) -> str:
        self.auto_includes.add("<iostream>")
        if not parts:
            return f"{indent}std::cout << std::endl;"
        return f"{indent}std::cout << {' << '.join(parts)} << std::endl;"

    def emit_input_empty(self, indent: str) -> str:
        self.auto_includes.add("<iostream>")
        return f"{indent}std::cin.get();"

    def emit_input_prompt(self, indent: str, prompt_code: str) -> str:
        self.auto_includes.add("<iostream>")
        self.auto_includes.add("<string>")
        self.needs_input_helper = True
        return f"{indent}sclt_input({prompt_code});"

    def emit_input_var(self, indent: str, var_name: str, is_new: bool) -> Tuple[List[str], str]:
        self.auto_includes.add("<iostream>")
        lines: List[str] = []
        if is_new:
            self.auto_includes.add("<string>")
            lines.append(f"{indent}std::string {var_name};")
        lines.append(f"{indent}std::cin >> {var_name};")
        return lines, "std::string"

    def emit_context_flag(self, indent: str, flag: str) -> List[str]:
        return [
            msg(self.lang, "gen_ctx_flag", indent=indent, flag=flag),
            f"{indent}bool {flag} = false;",
        ]

    def emit_aug_assign(self, indent: str, var_name: str, op: str, rhs: str) -> str:
        return f"{indent}{var_name} {op} {rhs};"

    def emit_assign(self, indent: str, var_name: str, rhs: str) -> str:
        return f"{indent}{var_name} = {rhs};"

    def emit_var_decl(self, indent: str, type_name: str, var_name: str, rhs: str) -> str:
        return f"{indent}{type_name} {var_name} = {rhs};"

    def count_abstract_tasks(self, abstracts: Dict) -> int:
        return 0

    def render_user_functions(self, user_funcs: Dict) -> List[str]:
        lines: List[str] = []
        for key, ufunc in user_funcs.items():
            is_trigger = isinstance(key, str) and key.startswith("__trigger_")
            inherit_meta = getattr(ufunc, "inherit_meta", "")

            for comment in getattr(ufunc, "leading_comments", []):
                lines.append(comment)

            if is_trigger:
                lines.append(f"// [SCLT_TRIGGER: {ufunc.raw_name}]")
            elif inherit_meta == "__skip__":
                lines.append("// [SCLT_FUNC_INHERIT_PART]")
            elif inherit_meta:
                lines.append(f"// [SCLT_FUNC_INHERIT: {inherit_meta}]")

            tpl_params = ", ".join(f"typename T_{p.name}" for p in ufunc.params)
            fn_params = ", ".join(f"T_{p.name} {p.name}" for p in ufunc.params)
            ret_type = "bool" if is_trigger else ("auto" if ufunc.has_return else "void")

            take_params = [p.name for p in ufunc.params if p.take]
            borrow_params = [p.name for p in ufunc.params if not p.take]

            if tpl_params:
                lines.append(f"template <{tpl_params}>")
            header_line = f"{ret_type} {ufunc.ident_name}({fn_params}) {{"
            header_comment = getattr(ufunc, "header_comment", "")
            if header_comment:
                header_line = f"{header_line} {header_comment}"
            lines.append(header_line)

            if take_params:
                lines.append(msg(self.lang, "gen_mem_take", params=", ".join(take_params)))
            if borrow_params:
                lines.append(msg(self.lang, "gen_mem_borrow", params=", ".join(borrow_params)))

            lines.extend(ufunc.body)
            lines.append("}")
            lines.append("")
        return lines

    def render_abstract_functions(self, abstracts: Dict) -> List[str]:
        """Компилирует abstract в реальный C++ struct со спецметками для декомпилятора."""
        lines: List[str] = []
        for tpl in abstracts.values():
            if getattr(tpl, "imported", False):
                continue

            for comment in getattr(tpl, "leading_comments", []):
                lines.append(comment)

            param_names = ", ".join(p.name for p in tpl.params)
            lines.append(f"// [SCLT_ABSTRACT: {tpl.raw_name}({param_names})]")

            if getattr(tpl, "condition_raw", ""):
                lines.append(f"// [SCLT_CONDITION: {tpl.condition_raw}]")

            if tpl.params:
                tpl_head = ", ".join(f"typename T_{p.name} = std::string" for p in tpl.params)
                lines.append(f"template <{tpl_head}>")

            header_line = f"struct sclt_abstract_{tpl.ident_name} {{"
            header_comment = getattr(tpl, "header_comment", "")
            if header_comment:
                header_line = f"{header_line} {header_comment}"
            lines.append(header_line)

            for p in tpl.params:
                lines.append(f"    T_{p.name} {p.name};")
            if tpl.params:
                lines.append("")

            for act in tpl.actions.values():
                act_param_names = ", ".join(p.name for p in act.params)
                lines.append(f"    // [SCLT_ACTION: {act.raw_name}({act_param_names})]")
                for raw_stmt in getattr(act, "raw_body_lines", []):
                    lines.append(f"    // [SCLT_ACTION_RAW: {raw_stmt}]")

                if act.params:
                    act_tpl = ", ".join(f"typename T_{p.name}" for p in act.params)
                    lines.append(f"    template <{act_tpl}>")
                act_fn_params = ", ".join(f"T_{p.name} {p.name}" for p in act.params)
                lines.append(f"    void {act.ident_name}({act_fn_params}) {{")
                lines.extend(getattr(act, "compiled_body_lines", []))
                lines.append("    }")
                lines.append("")

            lines.append("};")
            lines.append("// [/SCLT_ABSTRACT]")
            lines.append("")
        return lines

    def _render_file_helpers(self) -> List[str]:
        lines: List[str] = []
        if "read_file" in self.used_file_helpers:
            lines.extend(
                [
                    "inline std::string sclt_read_file(const std::string& path) {",
                    "    std::ifstream f(path, std::ios::in);",
                    "    if (!f.is_open()) return \"\";",
                    "    std::ostringstream ss;",
                    "    ss << f.rdbuf();",
                    "    return ss.str();",
                    "}",
                    "",
                ]
            )
        if "read_lines" in self.used_file_helpers:
            lines.extend(
                [
                    "inline std::vector<std::string> sclt_read_lines(const std::string& path) {",
                    "    std::vector<std::string> out;",
                    "    std::ifstream f(path, std::ios::in);",
                    "    std::string line;",
                    "    while (std::getline(f, line)) out.push_back(line);",
                    "    return out;",
                    "}",
                    "",
                ]
            )
        if "write_file" in self.used_file_helpers:
            lines.extend(
                [
                    "inline bool sclt_write_file(const std::string& path, const std::string& content) {",
                    "    std::ofstream f(path, std::ios::out | std::ios::trunc);",
                    "    if (!f.is_open()) return false;",
                    "    f << content;",
                    "    return true;",
                    "}",
                    "",
                ]
            )
        if "append_file" in self.used_file_helpers:
            lines.extend(
                [
                    "inline bool sclt_append_file(const std::string& path, const std::string& content) {",
                    "    std::ofstream f(path, std::ios::out | std::ios::app);",
                    "    if (!f.is_open()) return false;",
                    "    f << content;",
                    "    return true;",
                    "}",
                    "",
                ]
            )
        if "file_exists" in self.used_file_helpers:
            lines.extend(
                [
                    "inline bool sclt_file_exists(const std::string& path) {",
                    "    return std::filesystem::exists(path);",
                    "}",
                    "",
                ]
            )
        if "find_files" in self.used_file_helpers:
            lines.extend(
                [
                    "inline std::vector<std::string> sclt_find_files(const std::string& dir, const std::string& filter = \"\") {",
                    "    std::vector<std::string> out;",
                    "    if (!std::filesystem::exists(dir)) return out;",
                    "    for (const auto& entry : std::filesystem::directory_iterator(dir)) {",
                    "        if (!entry.is_regular_file()) continue;",
                    "        std::string p = entry.path().generic_string();",
                    "        if (filter.empty() || p.find(filter) != std::string::npos) out.push_back(p);",
                    "    }",
                    "    return out;",
                    "}",
                    "",
                ]
            )
        if "contains" in self.used_file_helpers:
            lines.extend(
                [
                    "inline bool sclt_contains(const std::string& haystack, const std::string& needle) {",
                    "    return haystack.find(needle) != std::string::npos;",
                    "}",
                    "template <typename T_Vec, typename T_Item>",
                    "inline bool sclt_contains(const T_Vec& vec, const T_Item& item) {",
                    "    return std::find(vec.begin(), vec.end(), item) != vec.end();",
                    "}",
                    "",
                ]
            )
        if "read_line" in self.used_file_helpers:
            lines.extend(
                [
                    "inline std::string sclt_read_line(std::fstream& f) {",
                    "    std::string line;",
                    "    if (!std::getline(f, line)) return \"\";",
                    "    return line;",
                    "}",
                    "",
                ]
            )
        if "write" in self.used_file_helpers:
            lines.extend(
                [
                    "template <typename T_Val>",
                    "inline void sclt_write(std::fstream& f, const T_Val& val) {",
                    "    f << val;",
                    "}",
                    "",
                ]
            )
        return lines

    def assemble(
        self,
        extension_blocks: List[str],
        user_funcs: Dict,
        abstracts: Dict,
        main_body: List[str],
        const_lines: Optional[List[str]] = None,
    ) -> str:
        abstract_defs = self.render_abstract_functions(abstracts)
        user_defs = self.render_user_functions(user_funcs)

        header_lines: List[str] = []
        if self.import_markers:
            header_lines.extend(self.import_markers)

        all_std_includes: List[str] = [f"#include {inc}" for inc in sorted(self.auto_includes)]

        header_lines.extend(all_std_includes)
        for c_inc in self.custom_includes:
            if c_inc not in header_lines:
                header_lines.append(c_inc)
        if all_std_includes or self.custom_includes or self.import_markers:
            header_lines.append("")

        if self.needs_vec2:
            header_lines.extend(
                [
                    "struct Vec2 {",
                    "    double x;",
                    "    double y;",
                    "};",
                    "",
                ]
            )

        if self.needs_vec3:
            header_lines.extend(
                [
                    "struct Vec3 {",
                    "    double x;",
                    "    double y;",
                    "    double z;",
                    "};",
                    "",
                ]
            )

        if self.needs_input_helper:
            header_lines.extend(
                [
                    'inline std::string sclt_input(const std::string& prompt = "") {',
                    "    if (!prompt.empty()) std::cout << prompt;",
                    "    std::string val;",
                    "    std::getline(std::cin, val);",
                    "    return val;",
                    "}",
                    "",
                ]
            )

        header_lines.extend(self._render_file_helpers())

        if const_lines:
            header_lines.extend(const_lines)
            header_lines.append("")

        full_lines = (
            header_lines
            + extension_blocks
            + abstract_defs
            + user_defs
            + ["int main() {"]
            + main_body
            + ["    return 0;", "}"]
        )
        return "\n".join(full_lines)


def create_generator(lang: str = "eng") -> CppGenerator:
    return CppGenerator(lang=lang)