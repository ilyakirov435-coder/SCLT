from __future__ import annotations

import re
from typing import Any, List, Optional

from .sim_models import (
    SimScope,
    SimVec2,
    SimVec3,
    SimulationError,
    format_runtime_value,
    is_ai_prompt_paren,
    msg,
    sanitize_ident,
    split_top_level_args,
)


class SimExprMixin:
    """Миксин вычисления выражений, f-строк и интерактивных условий для DSLSimulator."""

    def _render_prompt_parts(self, parts: List[str], scope: SimScope, line: int) -> str:
        rendered: List[str] = []
        for part in parts:
            p = part.strip()
            if not p:
                continue
            val = self._eval_expr(p, scope, line)
            rendered.append(format_runtime_value(val))
        return " ".join(x for x in rendered if x != "").strip()

    def _eval_fstring(self, inner: str, scope: SimScope, line: int) -> str:
        out: List[str] = []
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
                    out.append("".join(buf))
                    buf = []
                end = inner.find("}", i + 1)
                if end == -1:
                    buf.append(inner[i:])
                    break
                sub_expr = inner[i + 1 : end].strip()
                if sub_expr:
                    val = self._eval_expr(sub_expr, scope, line)
                    out.append(format_runtime_value(val))
                i = end + 1
            elif ch == "}" and i + 1 < n and inner[i + 1] == "}":
                buf.append("}")
                i += 2
            else:
                buf.append(ch)
                i += 1
        if buf:
            out.append("".join(buf))
        return "".join(out)

    def _ask_abstract_condition(self, prompt_text: str, line: int) -> int:
        while True:
            raw_ans = self._ask_input(f"condition: {prompt_text} (1/0): ", line).strip().lower()
            if raw_ans in ("1", "true", "yes", "y", "да", "д"):
                return 1
            if raw_ans in ("0", "false", "no", "n", "нет", "н"):
                return 0
            self._emit_line(msg(self.lang, "sim_bad_condition_input", line=line, cond=prompt_text, val=raw_ans))

    def _eval_expr(self, expr: str, scope: SimScope, line: int) -> Any:
        self._check_stopped()
        s = expr.strip()
        if not s:
            return None

        if s.startswith("(") and s.endswith(")") and not is_ai_prompt_paren(s):
            depth = 0
            in_str: Optional[str] = None
            escaped = False
            wraps_all = True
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
                        wraps_all = False
                        break
            if wraps_all:
                return self._eval_expr(s[1:-1], scope, line)

        arg_m = re.match(r"^arg\s*\((.*)\)$", s)
        if arg_m or is_ai_prompt_paren(s):
            inner = arg_m.group(1) if arg_m else s[1:-1]
            parts = split_top_level_args(inner)
            prompt_text = self._render_prompt_parts(parts, scope, line)
            return self._ask_abstract_condition(prompt_text, line)

        or_parts = self._split_by_operator(s, ["or", "||"])
        if len(or_parts) > 1:
            return any(bool(self._eval_expr(p, scope, line)) for p in or_parts)

        and_parts = self._split_by_operator(s, ["and", "&&"])
        if len(and_parts) > 1:
            return all(bool(self._eval_expr(p, scope, line)) for p in and_parts)

        not_m = re.match(r"^(?:not\s+|!\s*)(.+)$", s)
        if not_m:
            return not bool(self._eval_expr(not_m.group(1), scope, line))

        cmp_res = self._try_eval_comparison(s, scope, line)
        if cmp_res is not None:
            return cmp_res

        arith_res = self._try_eval_arithmetic(s, scope, line)
        if arith_res is not None:
            return arith_res

        if s.startswith("-") and len(s) > 1:
            val = self._eval_expr(s[1:], scope, line)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                return -val
            raise SimulationError(msg(self.lang, "sim_type_err", line=line, detail=f"-{type(val).__name__}"), line=line)

        if (s.startswith('f"') and s.endswith('"')) or (s.startswith("f'") and s.endswith("'")):
            return self._eval_fstring(s[2:-1], scope, line)

        if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
            return s[1:-1].replace("\\n", "\n").replace("\\t", "\t").replace('\\"', '"').replace("\\'", "'")

        if s == "true":
            return True
        if s == "false":
            return False

        if re.match(r"^0[xX][0-9a-fA-F]+$", s):
            return int(s, 16)
        if re.match(r"^\d+$", s):
            return int(s)
        if re.match(r"^\d+\.\d+$", s):
            return float(s)

        vec2_m = re.match(r"^Vec2\s*[\{\(](.*)[\}\)]$", s)
        if vec2_m:
            args = split_top_level_args(vec2_m.group(1))
            if len(args) != 2:
                raise SimulationError(msg(self.lang, "vec2_args", line=line, count=len(args)), line=line)
            vals = [float(self._eval_expr(a, scope, line)) for a in args]
            return SimVec2(vals[0], vals[1])

        vec3_m = re.match(r"^Vec3\s*[\{\(](.*)[\}\)]$", s)
        if vec3_m:
            args = split_top_level_args(vec3_m.group(1))
            if len(args) not in (2, 3):
                raise SimulationError(msg(self.lang, "vec3_args", line=line, count=len(args)), line=line)
            vals = [float(self._eval_expr(a, scope, line)) for a in args]
            return SimVec3(vals[0], vals[1], vals[2] if len(vals) == 3 else 0.0)

        if s.startswith("[") and s.endswith("]"):
            inner = s[1:-1].strip()
            if not inner:
                raise SimulationError(msg(self.lang, "empty_list_literal", line=line), line=line)
            return [self._eval_expr(item, scope, line) for item in split_top_level_args(inner)]

        call_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*\((.*)\)$", s)
        if call_m:
            raw_fn = call_m.group(1)
            args_str = call_m.group(2).strip()
            args_raw = split_top_level_args(args_str) if args_str else []
            return self._invoke_callable(raw_fn, args_raw, scope, line)

        field_m = re.match(r"^([A-Za-z_][A-Za-z0-9_.\[\]-]*)\.([A-Za-z_][A-Za-z0-9_-]*)$", s)
        if field_m:
            base_obj = self._eval_expr(field_m.group(1), scope, line)
            attr = sanitize_ident(field_m.group(2))
            if hasattr(base_obj, attr):
                return getattr(base_obj, attr)
            raise SimulationError(
                msg(self.lang, "sim_attr_err", line=line, attr=attr, name=type(base_obj).__name__),
                line=line,
            )

        idx_m = re.match(r"^([A-Za-z_][A-Za-z0-9_.\[\]-]*)\[(.+)\]$", s)
        if idx_m:
            container = self._eval_expr(idx_m.group(1), scope, line)
            idx_val = self._eval_expr(idx_m.group(2), scope, line)
            if not isinstance(container, (list, str)):
                raise SimulationError(msg(self.lang, "sim_not_indexable", line=line, name=idx_m.group(1)), line=line)
            if not isinstance(idx_val, int) or isinstance(idx_val, bool):
                raise SimulationError(msg(self.lang, "sim_type_err", line=line, detail="index must be int"), line=line)
            if idx_val < 0 or idx_val >= len(container):
                raise SimulationError(msg(self.lang, "sim_index_err", line=line, index=idx_val, size=len(container)), line=line)
            return container[idx_val]

        return scope.get_var(sanitize_ident(s), line, self.lang)

    def _split_by_operator(self, expr: str, operators: List[str]) -> List[str]:
        parts: List[str] = []
        buf: List[str] = []
        depth_p = depth_b = depth_c = 0
        in_str: Optional[str] = None
        escaped = False
        n = len(expr)
        i = 0

        while i < n:
            ch = expr[i]
            if escaped:
                buf.append(ch)
                escaped = False
                i += 1
                continue
            if ch == "\\" and in_str is not None:
                buf.append(ch)
                escaped = True
                i += 1
                continue
            if in_str is not None:
                buf.append(ch)
                if ch == in_str:
                    in_str = None
                i += 1
                continue
            if ch in ('"', "'"):
                in_str = ch
                buf.append(ch)
                i += 1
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

            if depth_p == 0 and depth_b == 0 and depth_c == 0:
                matched_op: Optional[str] = None
                for op in operators:
                    if expr.startswith(op, i):
                        if op.isalpha():
                            prev_ok = i == 0 or not (expr[i - 1].isalnum() or expr[i - 1] == "_")
                            next_idx = i + len(op)
                            next_ok = next_idx >= n or not (expr[next_idx].isalnum() or expr[next_idx] == "_")
                            if prev_ok and next_ok:
                                matched_op = op
                                break
                        else:
                            matched_op = op
                            break
                if matched_op is not None:
                    parts.append("".join(buf).strip())
                    buf = []
                    i += len(matched_op)
                    continue

            buf.append(ch)
            i += 1

        if parts:
            parts.append("".join(buf).strip())
            return parts
        return [expr]

    def _try_eval_comparison(self, expr: str, scope: SimScope, line: int) -> Optional[bool]:
        ops = ["==", "!=", "<=", ">=", "<", ">"]
        depth_p = depth_b = depth_c = 0
        in_str: Optional[str] = None
        escaped = False
        n = len(expr)
        i = 0

        while i < n:
            ch = expr[i]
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

            if depth_p == 0 and depth_b == 0 and depth_c == 0:
                if expr.startswith(("<<", ">>"), i):
                    i += 2
                    continue
                for op in ops:
                    if expr.startswith(op, i):
                        lhs_str = expr[:i].strip()
                        rhs_str = expr[i + len(op) :].strip()
                        if not lhs_str or not rhs_str:
                            break
                        lhs = self._eval_expr(lhs_str, scope, line)
                        rhs = self._eval_expr(rhs_str, scope, line)
                        try:
                            if op == "==":
                                return lhs == rhs
                            if op == "!=":
                                return lhs != rhs
                            if op == "<=":
                                return lhs <= rhs
                            if op == ">=":
                                return lhs >= rhs
                            if op == "<":
                                return lhs < rhs
                            if op == ">":
                                return lhs > rhs
                        except TypeError as exc:
                            raise SimulationError(
                                msg(self.lang, "sim_type_err", line=line, detail=f"{type(lhs).__name__} {op} {type(rhs).__name__}"),
                                line=line,
                            ) from exc
            i += 1
        return None

    def _try_eval_arithmetic(self, expr: str, scope: SimScope, line: int) -> Any:
        for op_group in (["+", "-"], ["*", "/", "%"]):
            depth_p = depth_b = depth_c = 0
            last_pos = -1
            last_op = ""
            in_str: Optional[str] = None
            escaped = False
            for i, ch in enumerate(expr):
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

                if depth_p == 0 and depth_b == 0 and depth_c == 0 and i > 0 and ch in op_group:
                    prev_ch = expr[:i].rstrip()[-1:] if expr[:i].rstrip() else ""
                    if prev_ch and prev_ch not in ("+", "-", "*", "/", "%", "(", "[", "{", ",", "=", "<", ">", "!"):
                        last_pos = i
                        last_op = ch

            if last_pos > 0:
                lhs = self._eval_expr(expr[:last_pos], scope, line)
                rhs = self._eval_expr(expr[last_pos + 1 :], scope, line)
                return self._apply_binary_op(last_op, lhs, rhs, line)

        return None

    def _apply_binary_op(self, op: str, lhs: Any, rhs: Any, line: int) -> Any:
        try:
            if op == "+":
                if isinstance(lhs, str) or isinstance(rhs, str):
                    return f"{format_runtime_value(lhs)}{format_runtime_value(rhs)}"
                if isinstance(lhs, SimVec2) and isinstance(rhs, SimVec2):
                    return SimVec2(lhs.x + rhs.x, lhs.y + rhs.y)
                if isinstance(lhs, SimVec3) and isinstance(rhs, SimVec3):
                    return SimVec3(lhs.x + rhs.x, lhs.y + rhs.y, lhs.z + rhs.z)
                return lhs + rhs
            if op == "-":
                if isinstance(lhs, SimVec2) and isinstance(rhs, SimVec2):
                    return SimVec2(lhs.x - rhs.x, lhs.y - rhs.y)
                if isinstance(lhs, SimVec3) and isinstance(rhs, SimVec3):
                    return SimVec3(lhs.x - rhs.x, lhs.y - rhs.y, lhs.z - rhs.z)
                return lhs - rhs
            if op == "*":
                if isinstance(lhs, SimVec2) and isinstance(rhs, (int, float)):
                    return SimVec2(lhs.x * rhs, lhs.y * rhs)
                if isinstance(lhs, SimVec3) and isinstance(rhs, (int, float)):
                    return SimVec3(lhs.x * rhs, lhs.y * rhs, lhs.z * rhs)
                return lhs * rhs
            if op == "/":
                if rhs == 0:
                    raise SimulationError(msg(self.lang, "sim_div_zero", line=line), line=line)
                return lhs // rhs if (isinstance(lhs, int) and isinstance(rhs, int)) else lhs / rhs
            if op == "%":
                if rhs == 0:
                    raise SimulationError(msg(self.lang, "sim_div_zero", line=line), line=line)
                return lhs % rhs
        except SimulationError:
            raise
        except TypeError as exc:
            raise SimulationError(
                msg(self.lang, "sim_type_err", line=line, detail=f"{type(lhs).__name__} {op} {type(rhs).__name__}"),
                line=line,
            ) from exc
        return None