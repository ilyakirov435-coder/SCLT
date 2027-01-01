from __future__ import annotations

import re
from typing import List, Optional, Tuple

try:
    from langs.genCpp.lang.validator import (
        KEYWORDS_AND_BUILTINS,
        ParamDef,
        is_ai_prompt_paren,
        msg,
        replace_logical_operators,
        sanitize_ident,
        split_top_level_args,
        unify_element_types,
    )
except ImportError:
    from validator import (  # type: ignore
        KEYWORDS_AND_BUILTINS,
        ParamDef,
        is_ai_prompt_paren,
        msg,
        replace_logical_operators,
        sanitize_ident,
        split_top_level_args,
        unify_element_types,
    )


class ExprMixin:
    """Миксин для форматирования выражений, условий, f-строк и проверки памяти в выражениях."""

    def _check_expr_memory(self, expr: str, line_num: int) -> None:
        cleaned = re.sub(r"""(?:f?"[^"]*"|f?'[^']*')""", "", expr)
        for ident_m in re.finditer(r"(?<!\.)\b([A-Za-z_][A-Za-z0-9_-]*)\b", cleaned):
            raw_id = ident_m.group(1)
            if raw_id in KEYWORDS_AND_BUILTINS:
                continue
            ident = sanitize_ident(raw_id)
            self.mem_tracker.check_readable(ident, line_num)

    def _expand_fstring(self, inner: str, line_num: int) -> List[str]:
        parts: List[str] = []
        buf: List[str] = []
        i = 0
        n = len(inner)
        while i < n:
            ch = inner[i]
            if ch == "{":
                if i + 1 < n and inner[i + 1] == "{":
                    buf.append("{")
                    i += 2
                    continue
                if buf:
                    parts.append(self.generator.format_string("".join(buf))[0])
                    buf = []
                end = inner.find("}", i + 1)
                if end == -1:
                    buf.append(inner[i:])
                    break
                sub_expr = inner[i + 1 : end].strip()
                if sub_expr:
                    parts.append(self.format_expr(sub_expr, line_num)[0])
                i = end + 1
            elif ch == "}" and i + 1 < n and inner[i + 1] == "}":
                buf.append("}")
                i += 2
            else:
                buf.append(ch)
                i += 1
        if buf or not parts:
            parts.append(self.generator.format_string("".join(buf))[0])
        return parts

    def _apply_call_ownership(self, raw_name: str, args_raw_list: List[str], line_num: int) -> None:
        params: Optional[List[ParamDef]] = None
        if raw_name in self.user_funcs:
            params = self.user_funcs[raw_name].params
        elif raw_name in self.triggers:
            params = self.triggers[raw_name].params

        for i, arg_expr in enumerate(args_raw_list):
            arg_clean = arg_expr.strip()
            ident_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)$", arg_clean)
            if not ident_m:
                self._check_expr_memory(arg_clean, line_num)
                continue

            arg_ident = sanitize_ident(ident_m.group(1))
            is_take = False
            if params and i < len(params):
                is_take = params[i].take

            if is_take:
                if arg_ident in self.const_vars:
                    raise SyntaxError(msg(self.lang, "const_reassign", line=line_num, name=arg_ident))
                if arg_ident in self.stack_arrays:
                    raise SyntaxError(msg(self.lang, "free_stack", line=line_num, name=arg_ident))
                self.mem_tracker.move_to(arg_ident, raw_name, line_num)
            else:
                self.mem_tracker.check_readable(arg_ident, line_num)

    def format_expr(self, expr: str, line_num: int = 0) -> Tuple[str, str]:
        expr = expr.strip()
        if line_num > 0:
            self._check_expr_memory(expr, line_num)

        arg_m = re.match(r"^arg\s*\((.*)\)$", expr)
        if arg_m or is_ai_prompt_paren(expr):
            inner = arg_m.group(1) if arg_m else expr[1:-1]
            parts = split_top_level_args(inner)
            prompt_text = self._render_prompt_parts(parts, {})
            self.ai_tasks_count += 1
            if hasattr(self.generator, "format_ai_expr"):
                return self.generator.format_ai_expr(prompt_text)
            return f"/* [AI_EVAL: {prompt_text}] */ 0", "int"

        vec2_m = re.match(r"^Vec2\s*[\{\(](.*)[\}\)]$", expr)
        if vec2_m:
            args_list = split_top_level_args(vec2_m.group(1))
            if len(args_list) != 2:
                raise SyntaxError(msg(self.lang, "vec2_args", line=line_num, count=len(args_list)))
            formatted_args = [self.format_expr(a, line_num)[0] for a in args_list]
            return self.generator.format_vec2(formatted_args)

        vec3_m = re.match(r"^Vec3\s*[\{\(](.*)[\}\)]$", expr)
        if vec3_m:
            args_list = split_top_level_args(vec3_m.group(1))
            if len(args_list) not in (2, 3):
                raise SyntaxError(msg(self.lang, "vec3_args", line=line_num, count=len(args_list)))
            formatted_args = [self.format_expr(a, line_num)[0] for a in args_list]
            return self.generator.format_vec3(formatted_args)

        if expr.startswith("[") and expr.endswith("]"):
            inner = expr[1:-1].strip()
            if not inner:
                raise SyntaxError(msg(self.lang, "empty_list_literal", line=line_num))
            raw_items = split_top_level_args(inner)
            formatted_items: List[str] = []
            inferred_elems: List[str] = []
            for it in raw_items:
                c_code, c_type = self.format_expr(it, line_num)
                formatted_items.append(c_code)
                inferred_elems.append(c_type)
            elem_type = unify_element_types(inferred_elems)
            return self.generator.format_list(formatted_items, elem_type)

        func_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*\((.*)\)$", expr)
        if func_m:
            raw_fn = func_m.group(1)
            args_str = func_m.group(2).strip()
            args_list = split_top_level_args(args_str) if args_str else []
            formatted_args = [self.format_expr(a, line_num)[0] for a in args_list]
            res = self.generator.format_call(raw_fn, sanitize_ident(raw_fn), formatted_args)
            if line_num > 0:
                self._apply_call_ownership(raw_fn, args_list, line_num)
            return res

        if (expr.startswith('"') and expr.endswith('"')) or (expr.startswith("'") and expr.endswith("'")):
            inner = expr[1:-1]
            return self.generator.format_string(inner)

        if expr in ("true", "false"):
            return self.generator.format_bool(expr)

        if re.match(r"^0[xX][0-9a-fA-F]+$", expr):
            return self.generator.format_int(expr)

        neg_m = re.match(r"^-(\d+(?:\.\d+)?)$", expr)
        if neg_m:
            return self.generator.format_negative_number(neg_m.group(1))

        if re.match(r"^\d+$", expr):
            return self.generator.format_int(expr)
        if re.match(r"^\d+\.\d+$", expr):
            return self.generator.format_float(expr)

        field_m = re.match(r"^([A-Za-z_][A-Za-z0-9_.\[\]]*)\.([A-Za-z_][A-Za-z0-9_]*)$", expr)
        if field_m:
            base_expr = field_m.group(1)
            field_name = field_m.group(2)
            base_code, base_type = self.format_expr(base_expr, line_num)
            field_type = "double" if base_type in ("Vec2", "Vec3") and field_name in ("x", "y", "z") else "auto"
            return f"{base_code}.{field_name}", field_type

        idx_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\[(.+)\]$", expr)
        if idx_m:
            arr_ident = sanitize_ident(idx_m.group(1))
            idx_code, _ = self.format_expr(idx_m.group(2), line_num)
            arr_type = self.declared_vars.get(arr_ident, "auto")
            elem_type = "auto"
            vec_t_m = re.match(r"^std::(?:vector|array)<([^,>]+)", arr_type)
            if vec_t_m:
                elem_type = vec_t_m.group(1).strip()
            elif arr_type.endswith("*"):
                elem_type = arr_type[:-1].strip()
            return f"{arr_ident}[{idx_code}]", elem_type

        if any(op in expr for op in ("+", "-", "*", "/", "%", "&", "|", "^", "<<", ">>")):
            transformed = replace_logical_operators(expr)
            return self.generator.format_binary_expr(transformed, sanitize_ident)

        ident = sanitize_ident(expr)
        if ident in self.declared_vars:
            return ident, self.declared_vars[ident]

        return ident, "auto"

    def format_condition(self, cond: str, line_num: int) -> Tuple[str, List[str]]:
        cond = cond.strip()

        ai_cmp_m = re.match(r"^(\(.+\))\s*(==|!=)\s*(.+)$", cond)
        if ai_cmp_m and is_ai_prompt_paren(ai_cmp_m.group(1)):
            lhs_code, _ = self.format_expr(ai_cmp_m.group(1), line_num)
            rhs_code, _ = self.format_expr(ai_cmp_m.group(3), line_num)
            return f"({lhs_code} {ai_cmp_m.group(2)} {rhs_code})", []

        if is_ai_prompt_paren(cond):
            lhs_code, _ = self.format_expr(cond, line_num)
            return f"({lhs_code} == 1)", []

        if cond.startswith("(") and cond.endswith(")"):
            depth = 0
            wraps_all = True
            for i, ch in enumerate(cond):
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0 and i < len(cond) - 1:
                        wraps_all = False
                        break
            if wraps_all:
                cond = cond[1:-1].strip()

        self._check_expr_memory(cond, line_num)
        undeclared_flags: List[str] = []

        cmp_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*(==|!=)\s*(true|false)$", cond)
        if cmp_m:
            var_name = sanitize_ident(cmp_m.group(1))
            op = cmp_m.group(2)
            val = cmp_m.group(3)
            if var_name not in self.declared_vars:
                undeclared_flags.append(var_name)
                self.declared_vars[var_name] = self.generator.bool_type()
            return f"({var_name} {op} {val})", undeclared_flags

        if re.match(r"^[A-Za-z_][A-Za-z0-9_-]*$", cond) and cond not in ("true", "false", "not"):
            var_name = sanitize_ident(cond)
            if var_name not in self.declared_vars:
                undeclared_flags.append(var_name)
                self.declared_vars[var_name] = self.generator.bool_type()
            return f"({var_name})", undeclared_flags

        converted = replace_logical_operators(cond)
        converted = self.generator.format_binary_expr(converted, sanitize_ident)[0]
        return f"({converted})", undeclared_flags