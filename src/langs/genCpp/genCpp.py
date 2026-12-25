import re
from typing import Callable, Dict, List, Optional, Set, Tuple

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


class CppGenerator:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.needs_vec2: bool = False
        self.needs_vec3: bool = False
        self.needs_input_helper: bool = False
        self.auto_includes: Set[str] = set()
        self.custom_includes: List[str] = []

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
        for inc in other.custom_includes:
            if inc not in self.custom_includes:
                self.custom_includes.append(inc)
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
            if fn_name in BUILTIN_FUNCS:
                cpp_fn, header, _ = BUILTIN_FUNCS[fn_name]
                self.auto_includes.add(header)
                return f"{cpp_fn}("
            return f"{sanitize_fn(fn_name)}("

        transformed = re.sub(r"\b([A-Za-z_][A-Za-z0-9_-]*)\s*\(", replace_builtin, expr)
        return transformed, "auto"

    def emit_ai_step(self, indent: str, key: str, desc: str, var_name: str) -> str:
        return f"{indent}// [AI_TASK: [{key}] {desc} <{var_name}>]"

    def emit_return(self, indent: str, expr: Optional[str]) -> str:
        return f"{indent}return {expr};" if expr else f"{indent}return;"

    def emit_alloc_array(self, indent: str, var_name: str, type_name: str, size_code: str) -> Tuple[str, str]:
        return f"{indent}{type_name}* {var_name} = new {type_name}[{size_code}];", f"{type_name}*"

    def emit_alloc_obj(self, indent: str, var_name: str, type_name: str, args: List[str]) -> Tuple[str, str]:
        return f"{indent}{type_name}* {var_name} = new {type_name}({', '.join(args)});", f"{type_name}*"

    def emit_free(self, indent: str, var_name: str, is_array: bool) -> List[str]:
        del_op = "delete[]" if is_array else "delete"
        return [
            f"{indent}{del_op} {var_name};",
            f"{indent}{var_name} = nullptr;",
        ]

    def emit_call_ac_open(self, indent: str, ident_name: str, args: List[str]) -> str:
        return f"{indent}if ({ident_name}({', '.join(args)})) {{"

    def emit_call_af(self, indent: str, ident_name: str, args: List[str]) -> str:
        return f"{indent}{ident_name}({', '.join(args)});"

    def emit_if_open(self, indent: str, cond: str) -> str:
        if cond.startswith("(") and cond.endswith(")"):
            return f"{indent}if {cond} {{"
        return f"{indent}if ({cond}) {{"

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
            f"{indent}// [AI_TASK: контекстный флаг '{flag}' в блоке CALL AC - свяжи с состоянием]",
            f"{indent}bool {flag} = false;",
        ]

    def emit_aug_assign(self, indent: str, var_name: str, op: str, rhs: str) -> str:
        return f"{indent}{var_name} {op} {rhs};"

    def emit_assign(self, indent: str, var_name: str, rhs: str) -> str:
        return f"{indent}{var_name} = {rhs};"

    def emit_var_decl(self, indent: str, type_name: str, var_name: str, rhs: str) -> str:
        return f"{indent}{type_name} {var_name} = {rhs};"

    def count_abstract_tasks(self, abstracts: Dict) -> int:
        total = 0
        for adef in abstracts.values():
            if adef.kind == "AC":
                total += len(adef.steps)
        return total

    def render_user_functions(self, user_funcs: Dict) -> List[str]:
        lines: List[str] = []
        for ufunc in user_funcs.values():
            tpl_params = ", ".join(f"typename T_{p.name}" for p in ufunc.params)
            fn_params = ", ".join(f"T_{p.name} {p.name}" for p in ufunc.params)
            ret_type = "auto" if ufunc.has_return else "void"

            take_params = [p.name for p in ufunc.params if p.take]
            borrow_params = [p.name for p in ufunc.params if not p.take]

            if tpl_params:
                lines.append(f"template <{tpl_params}>")
            lines.append(f"{ret_type} {ufunc.ident_name}({fn_params}) {{")

            if take_params:
                lines.append(
                    f"    // [MEMORY_RULE: ПРАВО ВЛАДЕНИЯ (take) передано для: {', '.join(take_params)} - ОБЯЗАТЕЛЬНО освободи через delete / delete[]!]"
                )
            if borrow_params:
                lines.append(
                    f"    // [MEMORY_RULE: ТОЛЬКО ЧТЕНИЕ/ИСПОЛЬЗОВАНИЕ для: {', '.join(borrow_params)} - ЗАПРЕЩЕНО вызывать delete/free!]"
                )

            lines.extend(ufunc.body)
            lines.append("}")
            lines.append("")
        return lines

    def render_abstract_functions(self, abstracts: Dict) -> List[str]:
        lines: List[str] = []
        for adef in abstracts.values():
            tpl_params = ", ".join(f"typename T_{p.name} = int" for p in adef.params)
            fn_params = ", ".join(f"T_{p.name} {p.name} = T_{p.name}{{}}" for p in adef.params)
            ret_type = "void" if adef.kind == "AF" else "bool"

            take_params = [p.name for p in adef.params if p.take]
            borrow_params = [p.name for p in adef.params if not p.take]

            if tpl_params:
                lines.append(f"template <{tpl_params}>")
            lines.append(f"{ret_type} {adef.ident_name}({fn_params}) {{")

            if take_params:
                lines.append(
                    f"    // [MEMORY_RULE: ПРАВО ВЛАДЕНИЯ (take) передано для: {', '.join(take_params)} - ОБЯЗАТЕЛЬНО освободи через delete / delete[]!]"
                )
            if borrow_params:
                lines.append(
                    f"    // [MEMORY_RULE: ТОЛЬКО ЧТЕНИЕ/ИСПОЛЬЗОВАНИЕ для: {', '.join(borrow_params)} - ЗАПРЕЩЕНО вызывать delete/free!]"
                )

            if adef.kind == "AF":
                lines.extend(adef.body)
            else:
                for step in adef.steps:
                    lines.append(
                        f"    // [AI_TASK: {adef.kind} {adef.raw_name} - [{step.key}] {step.description} <{step.var_name}>]"
                    )
                lines.append("    return false;")

            lines.append("}")
            lines.append("")
        return lines

    def assemble(
        self,
        extension_blocks: List[str],
        user_funcs: Dict,
        abstracts: Dict,
        main_body: List[str],
    ) -> str:
        user_defs = self.render_user_functions(user_funcs)
        abstract_defs = self.render_abstract_functions(abstracts)

        header_lines: List[str] = []
        all_std_includes: List[str] = [f"#include {inc}" for inc in sorted(self.auto_includes)]

        header_lines.extend(all_std_includes)
        for c_inc in self.custom_includes:
            if c_inc not in header_lines:
                header_lines.append(c_inc)
        if all_std_includes or self.custom_includes:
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

        full_lines = (
            header_lines
            + extension_blocks
            + user_defs
            + abstract_defs
            + ["int main() {"]
            + main_body
            + ["    return 0;", "}"]
        )
        return "\n".join(full_lines)


def create_generator() -> CppGenerator:
    return CppGenerator()
