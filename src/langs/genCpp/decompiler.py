import re
import sys
from typing import List, Set, Tuple


class SCLTDecompiler:
    def __init__(self):
        self.af_names: Set[str] = set()
        self.ac_names: Set[str] = set()
        self.user_func_names: Set[str] = set()
        self.extra_includes: List[str] = []

    def _split_top_level(self, text: str, sep: str = ",") -> List[str]:
        parts: List[str] = []
        current: List[str] = []
        depth = 0
        in_str = False
        str_char = ""
        i = 0
        while i < len(text):
            ch = text[i]
            if in_str:
                current.append(ch)
                if ch == "\\" and i + 1 < len(text):
                    current.append(text[i + 1])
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
                elif text[i : i + len(sep)] == sep and depth == 0:
                    parts.append("".join(current).strip())
                    current = []
                    i += len(sep)
                    continue
                else:
                    current.append(ch)
            i += 1
        if current:
            val = "".join(current).strip()
            if val:
                parts.append(val)
        return parts

    def _convert_expr(self, expr: str) -> str:
        expr = expr.strip()

        vec2_m = re.match(
            r"^Vec2\s*\{\s*static_cast<double>\((.+)\)\s*,\s*static_cast<double>\((.+)\)\s*\}$",
            expr,
        )
        if vec2_m:
            x = self._convert_expr(vec2_m.group(1))
            y = self._convert_expr(vec2_m.group(2))
            return f"Vec2{{{x}, {y}}}"

        vec2_simple_m = re.match(r"^Vec2\s*\{(.+)\}$", expr)
        if vec2_simple_m:
            parts = [self._convert_expr(p) for p in self._split_top_level(vec2_simple_m.group(1), ",")]
            return f"Vec2{{{', '.join(parts)}}}"

        vec3_m = re.match(
            r"^Vec3\s*\{\s*static_cast<double>\((.+)\)\s*,\s*static_cast<double>\((.+)\)\s*,\s*static_cast<double>\((.+)\)\s*\}$",
            expr,
        )
        if vec3_m:
            x = self._convert_expr(vec3_m.group(1))
            y = self._convert_expr(vec3_m.group(2))
            z = self._convert_expr(vec3_m.group(3))
            return f"Vec3{{{x}, {y}, {z}}}"

        vec3_simple_m = re.match(r"^Vec3\s*\{(.+)\}$", expr)
        if vec3_simple_m:
            parts = [self._convert_expr(p) for p in self._split_top_level(vec3_simple_m.group(1), ",")]
            return f"Vec3{{{', '.join(parts)}}}"

        neg_m = re.match(r"^-\((\d+(?:\.\d+)?)\)$", expr)
        if neg_m:
            return f"-{neg_m.group(1)}"

        expr = re.sub(
            r"\bstd::(pow|sqrt|cbrt|hypot|exp|exp2|log|log10|log2|abs|fmod|ceil|floor|round|trunc|fma|gcd|lcm|clamp)\b",
            r"\1",
            expr,
        )
        expr = re.sub(r"\bsclt_input\s*\(", "input(", expr)

        return expr

    def _extract_brace_block(self, lines: List[str], start_idx: int) -> Tuple[List[str], int]:
        depth = 0
        opened = False
        body: List[str] = []
        idx = start_idx

        while idx < len(lines):
            line = lines[idx]
            for ch in line:
                if ch == "{":
                    depth += 1
                    opened = True
                elif ch == "}":
                    depth -= 1

            if opened:
                if idx > start_idx and depth > 0:
                    body.append(line)
                if depth == 0:
                    return body, idx + 1
            idx += 1

        return body, idx

    def _parse_func_params(self, fn_args_raw: str, body_lines: List[str]) -> List[str]:
        take_set: Set[str] = set()
        for bl in body_lines:
            m = re.search(
                r"//\s*\[MEMORY_RULE:\s*ПРАВО ВЛАДЕНИЯ \(take\) передано для:\s*([^\]]+?)\s*[-—]",
                bl,
            )
            if m:
                for p in m.group(1).split(","):
                    take_set.add(p.strip())

        if not fn_args_raw.strip():
            return []

        params_out: List[str] = []
        for raw_param in self._split_top_level(fn_args_raw, ","):
            p = raw_param.split("=")[0].strip()
            tokens = p.split()
            if not tokens:
                continue
            p_name = tokens[-1].lstrip("*&")
            if p_name in take_set:
                params_out.append(f"take {p_name}")
            else:
                params_out.append(p_name)
        return params_out

    def _decompile_statements(self, lines: List[str], indent_level: int = 0) -> List[str]:
        out: List[str] = []
        indent = "    " * indent_level
        idx = 0

        while idx < len(lines):
            raw = lines[idx]
            stripped = raw.strip()

            if not stripped:
                idx += 1
                continue

            if stripped.startswith("// [MEMORY_RULE:"):
                idx += 1
                continue

            if stripped.startswith("// [AI_TASK: контекстный флаг"):
                if idx + 1 < len(lines) and re.match(
                    r"^bool\s+[A-Za-z0-9_]+\s*=\s*false;$", lines[idx + 1].strip()
                ):
                    idx += 2
                    continue
                idx += 1
                continue

            ai_step_m = re.match(
                r"^//\s*\[AI_TASK:\s*(?:AC\s+[A-Za-z0-9_]+\s*[-—]\s*)?\[([^\]]+)\]\s*(.*?)\s*<([A-Za-z0-9_]+)>\s*\]$",
                stripped,
            )
            if ai_step_m:
                key, desc, var_name = ai_step_m.group(1), ai_step_m.group(2), ai_step_m.group(3)
                out.append(f'{indent}"{key}" = arg("{desc}", {var_name});')
                idx += 1
                continue

            if stripped.startswith("//"):
                out.append(f"{indent}{stripped}")
                idx += 1
                continue

            if stripped == "return 0;" and indent_level == 0:
                idx += 1
                continue

            if stripped == "return;":
                out.append(f"{indent}return;")
                idx += 1
                continue

            ret_m = re.match(r"^return\s+(.+);$", stripped)
            if ret_m:
                expr = self._convert_expr(ret_m.group(1))
                out.append(f"{indent}return {expr};")
                idx += 1
                continue

            alloc_arr_m = re.match(
                r"^([A-Za-z_][A-Za-z0-9_:<>*]*)\*\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*new\s+([A-Za-z_][A-Za-z0-9_:<>*]*)\[(.+)\];$",
                stripped,
            )
            if alloc_arr_m:
                var_name = alloc_arr_m.group(2)
                cpp_type = alloc_arr_m.group(3)
                size_expr = self._convert_expr(alloc_arr_m.group(4))
                out.append(f"{indent}ALLOC {var_name} = {cpp_type}[{size_expr}];")
                idx += 1
                continue

            alloc_obj_m = re.match(
                r"^([A-Za-z_][A-Za-z0-9_:<>*]*)\*\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*new\s+([A-Za-z_][A-Za-z0-9_:<>*]*)\((.*)\);$",
                stripped,
            )
            if alloc_obj_m:
                var_name = alloc_obj_m.group(2)
                cpp_type = alloc_obj_m.group(3)
                args_raw = alloc_obj_m.group(4).strip()
                args = (
                    [self._convert_expr(a) for a in self._split_top_level(args_raw, ",")]
                    if args_raw
                    else []
                )
                out.append(f"{indent}ALLOC {var_name} = {cpp_type}({', '.join(args)});")
                idx += 1
                continue

            free_m = re.match(r"^delete(?:\[\])?\s+([A-Za-z_][A-Za-z0-9_]*);$", stripped)
            if free_m:
                var_name = free_m.group(1)
                out.append(f"{indent}FREE {var_name};")
                if idx + 1 < len(lines) and lines[idx + 1].strip() == f"{var_name} = nullptr;":
                    idx += 2
                else:
                    idx += 1
                continue

            if stripped == "std::cout << std::endl;":
                out.append(f"{indent}print();")
                idx += 1
                continue

            cout_m = re.match(r"^std::cout\s*<<\s*(.+)\s*<<\s*std::endl;$", stripped)
            if cout_m:
                parts = self._split_top_level(cout_m.group(1), "<<")
                conv_parts = [self._convert_expr(p) for p in parts]
                out.append(f"{indent}print({', '.join(conv_parts)});")
                idx += 1
                continue

            if stripped == "std::cin.get();":
                out.append(f"{indent}input();")
                idx += 1
                continue

            fin_m = re.match(r"^sclt_input\((.*)\);$", stripped)
            if fin_m:
                arg = self._convert_expr(fin_m.group(1))
                out.append(f"{indent}input({arg});")
                idx += 1
                continue

            cin_decl_m = re.match(r"^std::string\s+([A-Za-z_][A-Za-z0-9_]*);$", stripped)
            if (
                cin_decl_m
                and idx + 1 < len(lines)
                and lines[idx + 1].strip() == f"std::cin >> {cin_decl_m.group(1)};"
            ):
                out.append(f"{indent}input({cin_decl_m.group(1)});")
                idx += 2
                continue

            cin_m = re.match(r"^std::cin\s*>>\s*([A-Za-z_][A-Za-z0-9_]*);$", stripped)
            if cin_m:
                out.append(f"{indent}input({cin_m.group(1)});")
                idx += 1
                continue

            for_m = re.match(
                r"^for\s*\(\s*int\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+?)\s*;\s*\1\s*([<>])\s*(.+?)\s*;\s*(?:\+\+\1|\1\s*\+=\s*(.+?))\s*\)\s*\{$",
                stripped,
            )
            if for_m:
                loop_var = for_m.group(1)
                start_val = self._convert_expr(for_m.group(2))
                stop_val = self._convert_expr(for_m.group(4))
                step_val = self._convert_expr(for_m.group(5)) if for_m.group(5) else None

                if step_val:
                    range_str = f"range({start_val}, {stop_val}, {step_val})"
                elif start_val == "0":
                    range_str = f"range({stop_val})"
                else:
                    range_str = f"range({start_val}, {stop_val})"

                body_lines, next_idx = self._extract_brace_block(lines, idx)
                out.append(f"{indent}for {loop_var} in {range_str}:")
                inner = self._decompile_statements(body_lines, indent_level + 1)
                out.extend(inner if inner else [f"{indent}    pass;"])
                idx = next_idx
                continue

            while_m = re.match(r"^while\s*\((.+)\)\s*\{$", stripped)
            if while_m:
                cond = self._convert_expr(while_m.group(1))
                body_lines, next_idx = self._extract_brace_block(lines, idx)
                out.append(f"{indent}while {cond}:")
                inner = self._decompile_statements(body_lines, indent_level + 1)
                out.extend(inner if inner else [f"{indent}    pass;"])
                idx = next_idx
                continue

            if_m = re.match(r"^if\s*\((.+)\)\s*\{$", stripped)
            if if_m:
                cond_raw = if_m.group(1).strip()
                body_lines, next_idx = self._extract_brace_block(lines, idx)

                call_ac_m = re.match(r"^([A-Za-z0-9_]+)\s*\((.*)\)$", cond_raw)
                if call_ac_m and call_ac_m.group(1) in self.ac_names:
                    ac_name = call_ac_m.group(1)
                    args_raw = call_ac_m.group(2).strip()
                    args = (
                        [self._convert_expr(a) for a in self._split_top_level(args_raw, ",")]
                        if args_raw
                        else []
                    )
                    out.append(f"{indent}CALL AC {ac_name}({', '.join(args)}):")
                else:
                    cond = self._convert_expr(cond_raw)
                    out.append(f"{indent}if {cond}:")

                inner = self._decompile_statements(body_lines, indent_level + 1)
                out.extend(inner if inner else [f"{indent}    pass;"])
                idx = next_idx

                if idx < len(lines) and lines[idx].strip() == "else {":
                    else_lines, after_else = self._extract_brace_block(lines, idx)
                    out.append(f"{indent}else:")
                    else_inner = self._decompile_statements(else_lines, indent_level + 1)
                    out.extend(else_inner if else_inner else [f"{indent}    pass;"])
                    idx = after_else
                continue

            typed_assign_m = re.match(
                r"^(?:int|double|float|bool|auto|std::string|Vec2|Vec3|[A-Za-z_][A-Za-z0-9_:<>]*\*?)\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+);$",
                stripped,
            )
            if typed_assign_m:
                var_name = typed_assign_m.group(1)
                rhs = self._convert_expr(typed_assign_m.group(2))
                out.append(f"{indent}{var_name} = {rhs};")
                idx += 1
                continue

            aug_m = re.match(
                r"^([A-Za-z_][A-Za-z0-9_]*)\s*(\+=|-=|\*=|/=|%=)\s*(.+);$", stripped
            )
            if aug_m:
                var_name = aug_m.group(1)
                op = aug_m.group(2)
                rhs = self._convert_expr(aug_m.group(3))
                out.append(f"{indent}{var_name} {op} {rhs};")
                idx += 1
                continue

            assign_m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+);$", stripped)
            if assign_m:
                var_name = assign_m.group(1)
                rhs = self._convert_expr(assign_m.group(2))
                out.append(f"{indent}{var_name} = {rhs};")
                idx += 1
                continue

            call_m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*\((.*)\);$", stripped)
            if call_m:
                fn_name = call_m.group(1)
                args_raw = call_m.group(2).strip()
                args = (
                    [self._convert_expr(a) for a in self._split_top_level(args_raw, ",")]
                    if args_raw
                    else []
                )
                if fn_name in self.af_names:
                    out.append(f"{indent}CALL AF {fn_name}({', '.join(args)});")
                else:
                    out.append(f"{indent}{fn_name}({', '.join(args)});")
                idx += 1
                continue

            out.append(f"{indent}{stripped}")
            idx += 1

        return out

    def decompile(self, cpp_source: str) -> str:
        self.af_names = set()
        self.ac_names = set()
        self.user_func_names = set()
        self.extra_includes = []

        raw_lines = cpp_source.splitlines()
        std_helpers = {"<iostream>", "<string>", "<cmath>", "<numeric>", "<algorithm>"}

        idx = 0
        dsl_defs: List[str] = []
        main_body: List[str] = []

        while idx < len(raw_lines):
            stripped = raw_lines[idx].strip()

            if not stripped:
                idx += 1
                continue

            inc_m = re.match(r'^#include\s+([<"][^>"]+[>"])$', stripped)
            if inc_m:
                inc_target = inc_m.group(1)
                if inc_target not in std_helpers:
                    clean_name = inc_target.strip('<>"')
                    if clean_name not in self.extra_includes:
                        self.extra_includes.append(clean_name)
                idx += 1
                continue

            if stripped in ("struct Vec2 {", "struct Vec3 {"):
                _, idx = self._extract_brace_block(raw_lines, idx)
                continue

            if stripped.startswith("inline std::string sclt_input"):
                _, idx = self._extract_brace_block(raw_lines, idx)
                continue

            if stripped.startswith("template <"):
                idx += 1
                if idx >= len(raw_lines):
                    break
                stripped = raw_lines[idx].strip()

            fn_m = re.match(r"^(void|bool|auto)\s+([A-Za-z_][A-Za-z0-9_]*)\s*\((.*)\)\s*\{$", stripped)
            if fn_m:
                ret_type = fn_m.group(1)
                fn_name = fn_m.group(2)
                fn_args_raw = fn_m.group(3)
                body_lines, next_idx = self._extract_brace_block(raw_lines, idx)

                if fn_name == "main":
                    main_body = self._decompile_statements(body_lines, indent_level=0)
                    idx = next_idx
                    continue

                params = self._parse_func_params(fn_args_raw, body_lines)
                param_str = ", ".join(params)

                is_ac = ret_type == "bool" and any("[AI_TASK: AC " in bl for bl in body_lines)
                is_af = ret_type == "void" and any("[AI_TASK: [" in bl for bl in body_lines)

                if is_ac:
                    self.ac_names.add(fn_name)
                    dsl_defs.append(f"CREATE AC {fn_name}({param_str}):")
                    for bl in body_lines:
                        step_m = re.search(
                            r"//\s*\[AI_TASK:\s*AC\s+[A-Za-z0-9_]+\s*[-—]\s*\[([^\]]+)\]\s*(.*?)\s*<([A-Za-z0-9_]+)>\s*\]",
                            bl,
                        )
                        if step_m:
                            dsl_defs.append(
                                f'    "{step_m.group(1)}" = arg("{step_m.group(2)}", {step_m.group(3)});'
                            )
                    dsl_defs.append("")
                elif is_af:
                    self.af_names.add(fn_name)
                    dsl_defs.append(f"CREATE AF {fn_name}({param_str}):")
                    inner = self._decompile_statements(body_lines, indent_level=1)
                    dsl_defs.extend(inner)
                    dsl_defs.append("")
                else:
                    self.user_func_names.add(fn_name)
                    dsl_defs.append(f"def {fn_name}({param_str}):")
                    inner = self._decompile_statements(body_lines, indent_level=1)
                    dsl_defs.extend(inner)
                    dsl_defs.append("")

                idx = next_idx
                continue

            if stripped == "int main() {":
                body_lines, next_idx = self._extract_brace_block(raw_lines, idx)
                main_body = self._decompile_statements(body_lines, indent_level=0)
                idx = next_idx
                continue

            idx += 1

        result_lines: List[str] = []
        for inc in self.extra_includes:
            result_lines.append(f"import {inc};")
        if self.extra_includes:
            result_lines.append("")

        result_lines.extend(dsl_defs)
        result_lines.extend(main_body)

        while result_lines and not result_lines[-1].strip():
            result_lines.pop()

        return "\n".join(result_lines)


def main():
    if len(sys.argv) < 2:
        print("Использование: python decompiler.py <input.cpp> [output.cpp]")
        sys.exit(1)

    in_path = sys.argv[1]
    out_path = sys.argv[2] if len(sys.argv) > 2 else in_path

    with open(in_path, "r", encoding="utf-8") as f:
        cpp_src = f.read()

    decompiler = SCLTDecompiler()
    dsl_code = decompiler.decompile(cpp_src)

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(dsl_code + "\n")
    print(f"Декомпилировано: {out_path}")


if __name__ == "__main__":
    main()
