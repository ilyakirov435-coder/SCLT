from __future__ import annotations

import copy
import math
import re
from typing import Any, List, Tuple

from .sim_models import (
    BreakSignal,
    ContinueSignal,
    KEYWORDS_AND_BUILTINS,
    ReturnSignal,
    SimAbstractAction,
    SimAbstractDef,
    SimFuncDef,
    SimHeapResource,
    SimScope,
    SimTriggerDef,
    SimulationError,
    coerce_input_value,
    format_runtime_value,
    is_ai_prompt_paren,
    msg,
    parse_sim_params,
    sanitize_ident,
    split_inline_comment,
    split_top_level_args,
)


class SimExecMixin:
    """Миксин сканирования блоков (abstract/trigger/func) и выполнения инструкций DSL."""

    MAX_LOOP_ITERATIONS = 100_000
    MAX_RECURSION_DEPTH = 128

    @staticmethod
    def _get_indent(raw_line: str) -> int:
        expanded = raw_line.replace("\t", "    ")
        return len(expanded) - len(expanded.lstrip(" "))

    def _collect_indented_block(
        self,
        indexed_lines: List[Tuple[int, str]],
        start_idx: int,
        parent_indent: int,
    ) -> Tuple[List[Tuple[int, str]], int]:
        block: List[Tuple[int, str]] = []
        idx = start_idx
        while idx < len(indexed_lines):
            line_no, raw = indexed_lines[idx]
            stripped = split_inline_comment(raw).strip()
            if not stripped:
                idx += 1
                continue
            if self._get_indent(raw) <= parent_indent:
                break
            block.append((line_no, raw))
            idx += 1
        return block, idx

    def _prescan_definitions(
        self,
        indexed_lines: List[Tuple[int, str]],
        top_level: bool = True,
    ) -> List[Tuple[int, str]]:
        exec_lines: List[Tuple[int, str]] = []
        idx = 0
        n = len(indexed_lines)

        while idx < n:
            line_no, raw = indexed_lines[idx]
            stripped = split_inline_comment(raw).strip()
            if not stripped:
                idx += 1
                continue

            cur_indent = self._get_indent(raw)

            if top_level and cur_indent == 0 and stripped.startswith("abstract "):
                m = re.match(r"^abstract\s+([A-Za-z_][A-Za-z0-9_-]*)\s*\(([^)]*)\)\s*:$", stripped)
                if not m:
                    raise SimulationError(msg(self.lang, "bad_abstract", line=line_no, header=stripped), line=line_no)
                abs_name = m.group(1)
                abs_params = parse_sim_params(m.group(2), line_no, self.lang)
                body, next_idx = self._collect_indented_block(indexed_lines, idx + 1, cur_indent)

                cond_parts: List[str] = []
                actions: dict[str, SimAbstractAction] = {}
                b_idx = 0
                while b_idx < len(body):
                    b_line_no, b_raw = body[b_idx]
                    b_stripped = split_inline_comment(b_raw).strip()
                    b_indent = self._get_indent(b_raw)

                    cond_m = re.match(r"^condition\s*\((.*)\)\s*;?$", b_stripped)
                    if cond_m:
                        cond_parts = split_top_level_args(cond_m.group(1).strip())
                        b_idx += 1
                        continue

                    act_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*\(([^)]*)\)\s*:$", b_stripped)
                    if act_m:
                        act_name = act_m.group(1)
                        act_params = parse_sim_params(act_m.group(2), b_line_no, self.lang)
                        act_body, next_b_idx = self._collect_indented_block(body, b_idx + 1, b_indent)
                        actions[act_name] = SimAbstractAction(
                            name=act_name,
                            params=act_params,
                            body_lines=act_body,
                        )
                        b_idx = next_b_idx
                        continue

                    raise SimulationError(msg(self.lang, "unknown_stmt", line=b_line_no, text=b_stripped), line=b_line_no)

                self.abstracts[abs_name] = SimAbstractDef(
                    name=abs_name,
                    params=abs_params,
                    condition_parts=cond_parts,
                    actions=actions,
                )
                idx = next_idx
                continue

            if top_level and cur_indent == 0 and stripped.startswith("trigger "):
                m = re.match(r"^trigger\s+([A-Za-z_][A-Za-z0-9_-]*)\s*\(([^)]*)\)\s*:$", stripped)
                if not m:
                    raise SimulationError(msg(self.lang, "bad_trigger", line=line_no, header=stripped), line=line_no)
                trig_name = m.group(1)
                trig_params = parse_sim_params(m.group(2), line_no, self.lang)
                trig_body, next_idx = self._collect_indented_block(indexed_lines, idx + 1, cur_indent)
                self.triggers[trig_name] = SimTriggerDef(
                    name=trig_name,
                    params=trig_params,
                    body_lines=trig_body,
                )
                idx = next_idx
                continue

            if top_level and cur_indent == 0 and stripped.startswith("func "):
                m = re.match(r"^func\s+([A-Za-z_][A-Za-z0-9_-]*)\s*\(([^)]*)\)\s*:$", stripped)
                if not m:
                    raise SimulationError(msg(self.lang, "bad_func", line=line_no, header=stripped), line=line_no)
                fn_name = m.group(1)
                fn_params = parse_sim_params(m.group(2), line_no, self.lang)
                fn_body, next_idx = self._collect_indented_block(indexed_lines, idx + 1, cur_indent)

                decorators: List[Tuple[str, List[str], int]] = []
                clean_fn_body: List[Tuple[int, str]] = []
                for f_line_no, f_raw in fn_body:
                    f_stripped = split_inline_comment(f_raw).strip()
                    dec_m = re.match(r"^@([A-Za-z_][A-Za-z0-9_-]*)\s*\((.*)\)\s*;?$", f_stripped)
                    if dec_m:
                        d_name = dec_m.group(1)
                        d_args = split_top_level_args(dec_m.group(2).strip()) if dec_m.group(2).strip() else []
                        decorators.append((d_name, d_args, f_line_no))
                    else:
                        clean_fn_body.append((f_line_no, f_raw))

                self.funcs[fn_name] = SimFuncDef(
                    name=fn_name,
                    params=fn_params,
                    body_lines=clean_fn_body,
                    decorators=decorators,
                )
                idx = next_idx
                continue

            exec_lines.append((line_no, raw))
            idx += 1

        self._bind_abstract_methods()
        return exec_lines

    def _bind_abstract_methods(self) -> None:
        for fn in list(self.funcs.values()):
            if not fn.decorators:
                continue
            for dec_name, dec_args_raw, dec_line in fn.decorators:
                tpl = self.abstracts.get(dec_name)
                if tpl is None:
                    raise SimulationError(msg(self.lang, "abstract_not_found", line=dec_line, name=dec_name), line=dec_line)
                if len(dec_args_raw) != len(tpl.params):
                    raise SimulationError(
                        msg(
                            self.lang,
                            "abstract_args_mismatch",
                            line=dec_line,
                            name=dec_name,
                            expected=len(tpl.params),
                            got=len(dec_args_raw),
                        ),
                        line=dec_line,
                    )

                for act_name, act_def in tpl.actions.items():
                    method_name = f"{fn.name}_{act_name}"
                    if method_name in self.funcs:
                        continue

                    combined_body: List[Tuple[int, str]] = []
                    for p_def, arg_raw in zip(tpl.params, dec_args_raw):
                        combined_body.append((dec_line, f"    {p_def.name} = {arg_raw}"))
                    combined_body.extend(fn.body_lines)
                    if tpl.condition_parts:
                        cond_expr = ", ".join(tpl.condition_parts)
                        combined_body.append((dec_line, f"    __sim_cond__({cond_expr})"))
                    combined_body.extend(act_def.body_lines)

                    self.funcs[method_name] = SimFuncDef(
                        name=method_name,
                        params=list(act_def.params),
                        body_lines=combined_body,
                    )

    def _invoke_callable(self, raw_name: str, args_raw: List[str], caller_scope: SimScope, line: int) -> Any:
        clean_name = sanitize_ident(raw_name)

        if clean_name == "len" and len(args_raw) == 1:
            return len(self._eval_expr(args_raw[0], caller_scope, line))
        if clean_name == "abs" and len(args_raw) == 1:
            return abs(self._eval_expr(args_raw[0], caller_scope, line))
        if clean_name == "min" and len(args_raw) >= 1:
            return min(self._eval_expr(a, caller_scope, line) for a in args_raw)
        if clean_name == "max" and len(args_raw) >= 1:
            return max(self._eval_expr(a, caller_scope, line) for a in args_raw)
        if clean_name == "int" and len(args_raw) == 1:
            return int(self._eval_expr(args_raw[0], caller_scope, line))
        if clean_name == "float" and len(args_raw) == 1:
            return float(self._eval_expr(args_raw[0], caller_scope, line))
        if clean_name in ("str", "string") and len(args_raw) == 1:
            return format_runtime_value(self._eval_expr(args_raw[0], caller_scope, line))
        if clean_name == "sqrt" and len(args_raw) == 1:
            return math.sqrt(float(self._eval_expr(args_raw[0], caller_scope, line)))

        fn_def = self.funcs.get(raw_name) or self.funcs.get(clean_name)
        trig_def = self.triggers.get(raw_name) or self.triggers.get(clean_name)

        if fn_def is None and trig_def is None:
            raise SimulationError(msg(self.lang, "sim_undef_func", line=line, name=raw_name), line=line)

        if self._call_depth >= self.MAX_RECURSION_DEPTH:
            raise SimulationError(
                msg(self.lang, "sim_recursion_limit", line=line, limit=self.MAX_RECURSION_DEPTH),
                line=line,
            )

        params = fn_def.params if fn_def is not None else trig_def.params  # type: ignore[union-attr]
        body_lines = fn_def.body_lines if fn_def is not None else trig_def.body_lines  # type: ignore[union-attr]
        target_label = fn_def.name if fn_def is not None else trig_def.name  # type: ignore[union-attr]

        if len(args_raw) != len(params):
            raise SimulationError(
                msg(self.lang, "sim_args_mismatch", line=line, name=target_label, expected=len(params), got=len(args_raw)),
                line=line,
            )

        local_scope = SimScope(parent=self.global_scope)
        for p_def, arg_expr in zip(params, args_raw):
            arg_clean = arg_expr.strip()
            ident_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)$", arg_clean)

            if p_def.take:
                if not ident_m:
                    raise SimulationError(msg(self.lang, "move_unalloc", line=line, name=arg_clean, target_fn=target_label), line=line)
                arg_ident = sanitize_ident(ident_m.group(1))
                owner = caller_scope.resolve_scope(arg_ident)
                if owner is None or arg_ident not in owner.heap:
                    if owner is not None and arg_ident in owner.stacks:
                        raise SimulationError(msg(self.lang, "free_stack", line=line, name=arg_ident), line=line)
                    raise SimulationError(msg(self.lang, "move_unalloc", line=line, name=arg_ident, target_fn=target_label), line=line)
                res = owner.heap[arg_ident]
                if res.freed:
                    raise SimulationError(msg(self.lang, "move_freed", line=line, name=arg_ident, target_fn=target_label), line=line)
                if res.moved_to is not None:
                    raise SimulationError(
                        msg(self.lang, "move_again", line=line, name=arg_ident, target_fn=target_label, moved_to=res.moved_to),
                        line=line,
                    )
                res.moved_to = target_label
                local_scope.heap[p_def.name] = SimHeapResource(kind=res.kind, value=res.value, alloc_line=line)
                local_scope.vars[p_def.name] = res.value
            else:
                local_scope.vars[p_def.name] = self._eval_expr(arg_expr, caller_scope, line)

        self._call_depth += 1
        try:
            self._exec_block(body_lines, local_scope, in_trigger=(trig_def is not None))
        except ReturnSignal as ret:
            self._verify_scope_freed(local_scope, target_label, is_trigger=(trig_def is not None))
            return ret.value
        finally:
            self._call_depth -= 1

        self._verify_scope_freed(local_scope, target_label, is_trigger=(trig_def is not None))
        return False if trig_def is not None else None

    def _verify_scope_freed(self, scope: SimScope, name: str, is_main: bool = False, is_trigger: bool = False) -> None:
        unfreed = [
            msg(self.lang, "leak_item", k=k, line=res.alloc_line)
            for k, res in scope.heap.items()
            if not res.freed and res.moved_to is None
        ]
        if unfreed:
            if is_main:
                label = msg(self.lang, "scope_main")
            elif is_trigger:
                label = msg(self.lang, "scope_trigger", name=name)
            else:
                label = msg(self.lang, "scope_func", name=name)
            first_line = next((res.alloc_line for res in scope.heap.values() if not res.freed and res.moved_to is None), 0)
            raise SimulationError(msg(self.lang, "leak_end", scope_label=label, leaks=", ".join(unfreed)), line=first_line)

    def _exec_import(self, target: str) -> None:
        base_name = target[:-4] if target.endswith(".cpp") else target
        if base_name in self.imported_modules:
            return
        self.imported_modules.add(base_name)
        ext_path = self.extension_dir / f"{base_name}.cpp"
        if ext_path.is_file():
            ext_src = ext_path.read_text(encoding="utf-8")
            ext_lines = list(enumerate(ext_src.splitlines(), start=1))
            exec_lines = self._prescan_definitions(ext_lines, top_level=True)
            self._exec_block(exec_lines, self.global_scope, in_trigger=False)

    def _exec_block(
        self,
        indexed_lines: List[Tuple[int, str]],
        scope: SimScope,
        in_trigger: bool = False,
    ) -> None:
        if not indexed_lines:
            return

        base_indent = self._get_indent(indexed_lines[0][1])
        idx = 0
        n = len(indexed_lines)

        while idx < n:
            line_no, raw = indexed_lines[idx]
            self._check_stopped()

            stripped = split_inline_comment(raw).strip()
            if not stripped:
                idx += 1
                continue

            cur_indent = self._get_indent(raw)
            if cur_indent < base_indent:
                break

            sim_cond_m = re.match(r"^__sim_cond__\s*\((.*)\)$", stripped)
            if sim_cond_m:
                parts = split_top_level_args(sim_cond_m.group(1))
                cond_text = self._render_prompt_parts(parts, scope, line_no)
                if cond_text:
                    self._emit_line(f"condition: {cond_text}")
                idx += 1
                continue

            imp_m = re.match(r"^import\s+(.+?)\s*;?$", stripped)
            if imp_m:
                self._exec_import(imp_m.group(1).strip().strip('"').strip("'"))
                idx += 1
                continue

            from_m = re.match(r"^from\s+([A-Za-z0-9_./\"'-]+)\s+import\s+(.+?)\s*;?$", stripped)
            if from_m:
                self._exec_import(from_m.group(1).strip().strip('"').strip("'"))
                idx += 1
                continue

            if in_trigger and stripped in ("true", "true;"):
                raise ReturnSignal(True)
            if in_trigger and stripped in ("false", "false;"):
                raise ReturnSignal(False)

            arg_stmt_m = re.match(r"^arg\s*\((.*)\)\s*;?$", stripped)
            if arg_stmt_m:
                parts = split_top_level_args(arg_stmt_m.group(1))
                prompt_text = self._render_prompt_parts(parts, scope, line_no)
                self._emit_line(f"arg: {prompt_text}")
                idx += 1
                continue

            print_m = re.match(r"^print\s*\((.*)\)\s*;?$", stripped)
            if print_m:
                args_raw = print_m.group(1).strip()
                if not args_raw:
                    self._emit_line("")
                else:
                    args_list = split_top_level_args(args_raw)
                    out_parts = [format_runtime_value(self._eval_expr(a, scope, line_no)) for a in args_list]
                    self._emit_line(" ".join(out_parts))
                idx += 1
                continue

            input_m = re.match(r"^input\s*\((.*)\)\s*;?$", stripped)
            if input_m:
                args_raw = input_m.group(1).strip()
                if not args_raw:
                    self._ask_input("", line_no)
                else:
                    args_list = split_top_level_args(args_raw)
                    pending_prompt = ""
                    for arg in args_list:
                        a_s = arg.strip()
                        if (a_s.startswith('"') and a_s.endswith('"')) or (a_s.startswith("'") and a_s.endswith("'")):
                            pending_prompt = str(self._eval_expr(a_s, scope, line_no))
                        else:
                            var_name = sanitize_ident(a_s)
                            owner = scope.resolve_scope(var_name)
                            if owner is not None and var_name in owner.consts:
                                raise SimulationError(msg(self.lang, "const_reassign", line=line_no, name=var_name), line=line_no)
                            existing = owner.vars.get(var_name) if owner is not None else None
                            user_raw = self._ask_input(pending_prompt, line_no)
                            pending_prompt = ""
                            scope.set_var(var_name, coerce_input_value(user_raw, existing), line_no, self.lang)
                    if pending_prompt:
                        # Промпт без переменной — показываем приглашение, ждём ввод.
                        self._ask_input(pending_prompt, line_no)
                idx += 1
                continue

            const_m = re.match(r"^const\s+([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*(.+?)\s*;?$", stripped)
            if const_m:
                c_name = sanitize_ident(const_m.group(1))
                if c_name in scope.consts or c_name in scope.vars:
                    raise SimulationError(msg(self.lang, "const_reassign", line=line_no, name=c_name), line=line_no)
                scope.vars[c_name] = self._eval_expr(const_m.group(2), scope, line_no)
                scope.consts.add(c_name)
                idx += 1
                continue

            stack_m = re.match(r"^stack\s+([A-Za-z_][A-Za-z0-9_-]*)\s*\[(.+?)\]\s*=\s*(.+?)\s*;?$", stripped)
            if stack_m:
                var_name = sanitize_ident(stack_m.group(1))
                size_raw = stack_m.group(2).strip()
                rhs_raw = stack_m.group(3).strip()
                if not re.match(r"^\d+$", size_raw) or int(size_raw) <= 0:
                    raise SimulationError(msg(self.lang, "stack_size_invalid", line=line_no, name=var_name), line=line_no)
                size_int = int(size_raw)
                if rhs_raw.startswith("[") and rhs_raw.endswith("]"):
                    inner = rhs_raw[1:-1].strip()
                    raw_items = split_top_level_args(inner) if inner else []
                    if len(raw_items) != size_int:
                        raise SimulationError(
                            msg(self.lang, "stack_init_mismatch", line=line_no, name=var_name, got=len(raw_items), size=size_int),
                            line=line_no,
                        )
                    arr = [self._eval_expr(it, scope, line_no) for it in raw_items]
                else:
                    fill_val = self._eval_expr(rhs_raw, scope, line_no)
                    arr = [copy.deepcopy(fill_val) for _ in range(size_int)]
                scope.vars[var_name] = arr
                scope.stacks.add(var_name)
                idx += 1
                continue

            alloc_m = re.match(r"^(?:alloc|ALLOC)\s+([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*(.+?)\s*;?$", stripped)
            if alloc_m:
                var_name = sanitize_ident(alloc_m.group(1))
                rhs = alloc_m.group(2).strip()
                if var_name in scope.heap and not scope.heap[var_name].freed and scope.heap[var_name].moved_to is None:
                    raise SimulationError(msg(self.lang, "alloc_exists", line=line_no, name=var_name), line=line_no)

                file_m = re.match(r"^file\s*\((.*)\)$", rhs)
                arr_m = re.match(r"^([A-Za-z_][A-Za-z0-9_:<>*]*)\s*\[(.+)\]$", rhs)
                obj_m = re.match(r"^([A-Za-z_][A-Za-z0-9_:<>*]*)\s*\((.*)\)$", rhs)

                if file_m:
                    args_list = split_top_level_args(file_m.group(1).strip()) if file_m.group(1).strip() else []
                    if not (1 <= len(args_list) <= 2):
                        raise SimulationError(msg(self.lang, "file_args", line=line_no, count=len(args_list)), line=line_no)
                    path_val = str(self._eval_expr(args_list[0], scope, line_no))
                    mode_val = str(self._eval_expr(args_list[1], scope, line_no)) if len(args_list) == 2 else "r"
                    res_val: Any = f"<file:{path_val}:{mode_val}>"
                    res_kind = "file"
                elif arr_m:
                    size_val = int(self._eval_expr(arr_m.group(2), scope, line_no))
                    res_val = [0 for _ in range(max(0, size_val))]
                    res_kind = "array"
                elif obj_m and obj_m.group(1) not in KEYWORDS_AND_BUILTINS:
                    type_name = obj_m.group(1).strip()
                    args_list = split_top_level_args(obj_m.group(2).strip()) if obj_m.group(2).strip() else []
                    eval_args = [self._eval_expr(a, scope, line_no) for a in args_list]
                    res_val = f"<{type_name}({', '.join(format_runtime_value(x) for x in eval_args)})>"
                    res_kind = "obj"
                else:
                    res_val = self._eval_expr(rhs, scope, line_no)
                    res_kind = "value"

                scope.heap[var_name] = SimHeapResource(kind=res_kind, value=res_val, alloc_line=line_no)
                scope.vars[var_name] = res_val
                idx += 1
                continue

            free_m = re.match(r"^(?:free|FREE)\s+([A-Za-z_][A-Za-z0-9_-]*)\s*;?$", stripped)
            if free_m:
                var_name = sanitize_ident(free_m.group(1))
                owner = scope.resolve_scope(var_name)
                if owner is not None and var_name in owner.consts:
                    raise SimulationError(msg(self.lang, "free_const", line=line_no, name=var_name), line=line_no)
                if owner is not None and var_name in owner.stacks:
                    raise SimulationError(msg(self.lang, "free_stack", line=line_no, name=var_name), line=line_no)
                if owner is None or var_name not in owner.heap:
                    raise SimulationError(msg(self.lang, "free_unalloc", line=line_no, name=var_name), line=line_no)
                res = owner.heap[var_name]
                if res.freed:
                    raise SimulationError(msg(self.lang, "double_free", line=line_no, name=var_name), line=line_no)
                if res.moved_to is not None:
                    raise SimulationError(msg(self.lang, "free_moved", line=line_no, name=var_name, moved_to=res.moved_to), line=line_no)
                res.freed = True
                idx += 1
                continue

            if stripped in ("break", "break;"):
                if self._loop_depth <= 0:
                    raise SimulationError(msg(self.lang, "break_outside_loop", line=line_no), line=line_no)
                raise BreakSignal()

            if stripped in ("continue", "continue;"):
                if self._loop_depth <= 0:
                    raise SimulationError(msg(self.lang, "continue_outside_loop", line=line_no), line=line_no)
                raise ContinueSignal()

            ret_m = re.match(r"^return(?:\s+(.+?))?\s*;?$", stripped)
            if ret_m:
                expr_raw = ret_m.group(1)
                raise ReturnSignal(self._eval_expr(expr_raw, scope, line_no) if expr_raw else None)

            while_m = re.match(r"^while\s+(.+)\s*:$", stripped)
            if while_m:
                cond_expr = while_m.group(1)
                body_lines, next_idx = self._collect_indented_block(indexed_lines, idx + 1, cur_indent)
                self._loop_depth += 1
                iters = 0
                try:
                    while bool(self._eval_expr(cond_expr, scope, line_no)):
                        self._check_stopped()
                        iters += 1
                        if iters > self.MAX_LOOP_ITERATIONS:
                            raise SimulationError(msg(self.lang, "sim_loop_limit", line=line_no, limit=self.MAX_LOOP_ITERATIONS), line=line_no)
                        try:
                            self._exec_block(body_lines, scope, in_trigger=in_trigger)
                        except ContinueSignal:
                            continue
                        except BreakSignal:
                            break
                finally:
                    self._loop_depth -= 1
                idx = next_idx
                continue

            for_range_m = re.match(r"^for\s+([A-Za-z_][A-Za-z0-9_-]*)\s+in\s+range\s*\((.+)\)\s*:$", stripped)
            if for_range_m:
                loop_var = sanitize_ident(for_range_m.group(1))
                r_args_raw = split_top_level_args(for_range_m.group(2))
                if not (1 <= len(r_args_raw) <= 3):
                    raise SimulationError(msg(self.lang, "range_args", line=line_no, count=len(r_args_raw)), line=line_no)
                r_vals = [int(self._eval_expr(a, scope, line_no)) for a in r_args_raw]
                py_range = range(*r_vals)

                body_lines, next_idx = self._collect_indented_block(indexed_lines, idx + 1, cur_indent)
                self._loop_depth += 1
                iters = 0
                try:
                    for val in py_range:
                        self._check_stopped()
                        iters += 1
                        if iters > self.MAX_LOOP_ITERATIONS:
                            raise SimulationError(msg(self.lang, "sim_loop_limit", line=line_no, limit=self.MAX_LOOP_ITERATIONS), line=line_no)
                        scope.set_var(loop_var, val, line_no, self.lang)
                        try:
                            self._exec_block(body_lines, scope, in_trigger=in_trigger)
                        except ContinueSignal:
                            continue
                        except BreakSignal:
                            break
                finally:
                    self._loop_depth -= 1
                idx = next_idx
                continue

            for_each_m = re.match(r"^for\s+([A-Za-z_][A-Za-z0-9_-]*)\s+in\s+(.+?)\s*:$", stripped)
            if for_each_m:
                loop_var = sanitize_ident(for_each_m.group(1))
                iterable = self._eval_expr(for_each_m.group(2), scope, line_no)
                if not isinstance(iterable, (list, str)):
                    raise SimulationError(msg(self.lang, "sim_not_iterable", line=line_no), line=line_no)
                body_lines, next_idx = self._collect_indented_block(indexed_lines, idx + 1, cur_indent)
                self._loop_depth += 1
                iters = 0
                try:
                    for item in iterable:
                        self._check_stopped()
                        iters += 1
                        if iters > self.MAX_LOOP_ITERATIONS:
                            raise SimulationError(msg(self.lang, "sim_loop_limit", line=line_no, limit=self.MAX_LOOP_ITERATIONS), line=line_no)
                        scope.set_var(loop_var, item, line_no, self.lang)
                        try:
                            self._exec_block(body_lines, scope, in_trigger=in_trigger)
                        except ContinueSignal:
                            continue
                        except BreakSignal:
                            break
                finally:
                    self._loop_depth -= 1
                idx = next_idx
                continue

            if stripped.startswith("elif ") and stripped.endswith(":"):
                raise SimulationError(msg(self.lang, "elif_without_if", line=line_no), line=line_no)

            if_m = re.match(r"^if\s+(.+)\s*:$", stripped)
            if if_m:
                branches: List[Tuple[str | None, int, List[Tuple[int, str]]]] = []
                if_body, scan_idx = self._collect_indented_block(indexed_lines, idx + 1, cur_indent)
                branches.append((if_m.group(1), line_no, if_body))

                while scan_idx < n:
                    b_line_no, b_raw = indexed_lines[scan_idx]
                    b_stripped = split_inline_comment(b_raw).strip()
                    if not b_stripped:
                        scan_idx += 1
                        continue
                    if self._get_indent(b_raw) != cur_indent:
                        break
                    elif_m = re.match(r"^elif\s+(.+)\s*:$", b_stripped)
                    if elif_m:
                        elif_body, scan_idx = self._collect_indented_block(indexed_lines, scan_idx + 1, cur_indent)
                        branches.append((elif_m.group(1), b_line_no, elif_body))
                        continue
                    if b_stripped == "else:":
                        else_body, scan_idx = self._collect_indented_block(indexed_lines, scan_idx + 1, cur_indent)
                        branches.append((None, b_line_no, else_body))
                    break

                for cond_expr, b_line, b_body in branches:
                    if cond_expr is None or bool(self._eval_expr(cond_expr, scope, b_line)):
                        self._exec_block(b_body, scope, in_trigger=in_trigger)
                        break

                idx = scan_idx
                continue

            trig_handler_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*\((.*)\)\s*:$", stripped)
            if trig_handler_m:
                trig_raw = trig_handler_m.group(1)
                if trig_raw not in self.triggers and sanitize_ident(trig_raw) not in self.triggers:
                    raise SimulationError(msg(self.lang, "trigger_not_found", line=line_no, name=trig_raw), line=line_no)
                args_str = trig_handler_m.group(2).strip()
                args_raw = split_top_level_args(args_str) if args_str else []
                handler_body, next_idx = self._collect_indented_block(indexed_lines, idx + 1, cur_indent)

                if bool(self._invoke_callable(trig_raw, args_raw, scope, line_no)):
                    self._exec_block(handler_body, scope, in_trigger=in_trigger)
                idx = next_idx
                continue

            assign_m = re.match(r"^([A-Za-z_][A-Za-z0-9_.\[\]-]*)\s*=\s*(.+?)\s*;?$", stripped)
            if assign_m:
                lhs_raw = assign_m.group(1).strip()
                rhs_raw = assign_m.group(2).strip()

                rhs_input_m = re.match(r"^input\s*\((.*)\)$", rhs_raw)
                rhs_arg_m = re.match(r"^arg\s*\((.*)\)$", rhs_raw)

                if rhs_input_m:
                    in_args = split_top_level_args(rhs_input_m.group(1).strip()) if rhs_input_m.group(1).strip() else []
                    prompt_txt = self._render_prompt_parts(in_args, scope, line_no) if in_args else ""
                    user_raw = self._ask_input(prompt_txt, line_no)
                    root_name = sanitize_ident(re.split(r"[.\[]", lhs_raw, maxsplit=1)[0])
                    owner = scope.resolve_scope(root_name)
                    existing = owner.vars.get(root_name) if owner is not None else None
                    val = coerce_input_value(user_raw, existing)
                elif rhs_arg_m or is_ai_prompt_paren(rhs_raw):
                    inner = rhs_arg_m.group(1) if rhs_arg_m else rhs_raw[1:-1]
                    parts = split_top_level_args(inner)
                    prompt_txt = self._render_prompt_parts(parts, scope, line_no)
                    self._emit_line(f"arg: {prompt_txt}")
                    val = f"<arg: {prompt_txt}>"
                else:
                    val = self._eval_expr(rhs_raw, scope, line_no)

                self._assign_target(lhs_raw, val, scope, line_no)
                idx += 1
                continue

            aug_m = re.match(r"^([A-Za-z_][A-Za-z0-9_.\[\]-]*)\s*(\+=|-=|\*=|/=|%=)\s*(.+?)\s*;?$", stripped)
            if aug_m:
                lhs_raw = aug_m.group(1).strip()
                op = aug_m.group(2)[0]
                rhs_val = self._eval_expr(aug_m.group(3), scope, line_no)
                cur_val = self._eval_expr(lhs_raw, scope, line_no)
                self._assign_target(lhs_raw, self._apply_binary_op(op, cur_val, rhs_val, line_no), scope, line_no)
                idx += 1
                continue

            short_list_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*\[(.+)\]\s*;?$", stripped)
            if short_list_m:
                var_name = sanitize_ident(short_list_m.group(1))
                scope.set_var(var_name, self._eval_expr(f"[{short_list_m.group(2)}]", scope, line_no), line_no, self.lang)
                idx += 1
                continue

            call_stmt_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*\((.*)\)\s*;?$", stripped)
            if call_stmt_m:
                raw_fn = call_stmt_m.group(1)
                args_str = call_stmt_m.group(2).strip()
                args_raw = split_top_level_args(args_str) if args_str else []
                self._invoke_callable(raw_fn, args_raw, scope, line_no)
                idx += 1
                continue

            raise SimulationError(msg(self.lang, "unknown_stmt", line=line_no, text=stripped), line=line_no)

    def _assign_target(self, lhs_raw: str, value: Any, scope: SimScope, line: int) -> None:
        field_m = re.match(r"^([A-Za-z_][A-Za-z0-9_.\[\]-]*)\.([A-Za-z_][A-Za-z0-9_-]*)$", lhs_raw)
        if field_m:
            root_ident = sanitize_ident(re.split(r"[.\[]", lhs_raw, maxsplit=1)[0])
            owner = scope.resolve_scope(root_ident)
            if owner is not None and root_ident in owner.consts:
                raise SimulationError(msg(self.lang, "const_reassign", line=line, name=root_ident), line=line)
            obj = self._eval_expr(field_m.group(1), scope, line)
            attr = sanitize_ident(field_m.group(2))
            if hasattr(obj, attr):
                setattr(obj, attr, float(value) if isinstance(getattr(obj, attr), float) else value)
                return
            raise SimulationError(msg(self.lang, "sim_attr_err", line=line, attr=attr, name=type(obj).__name__), line=line)

        idx_m = re.match(r"^([A-Za-z_][A-Za-z0-9_.\[\]-]*)\[(.+)\]$", lhs_raw)
        if idx_m:
            root_ident = sanitize_ident(re.split(r"[.\[]", lhs_raw, maxsplit=1)[0])
            owner = scope.resolve_scope(root_ident)
            if owner is not None and root_ident in owner.consts:
                raise SimulationError(msg(self.lang, "const_reassign", line=line, name=root_ident), line=line)
            container = self._eval_expr(idx_m.group(1), scope, line)
            idx_val = self._eval_expr(idx_m.group(2), scope, line)
            if not isinstance(container, list):
                raise SimulationError(msg(self.lang, "sim_not_indexable", line=line, name=idx_m.group(1)), line=line)
            if not isinstance(idx_val, int) or isinstance(idx_val, bool):
                raise SimulationError(msg(self.lang, "sim_type_err", line=line, detail="index must be int"), line=line)
            if idx_val < 0 or idx_val >= len(container):
                raise SimulationError(msg(self.lang, "sim_index_err", line=line, index=idx_val, size=len(container)), line=line)
            container[idx_val] = value
            return

        scope.set_var(sanitize_ident(lhs_raw), value, line, self.lang)