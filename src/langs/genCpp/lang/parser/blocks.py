from __future__ import annotations

import re
from typing import Dict, List, Optional

try:
    from langs.genCpp.lang.validator import (
        AbstractActionDef,
        AbstractTemplate,
        DecoratorBind,
        MemoryTracker,
        ParamDef,
        TriggerDef,
        UserFuncDef,
        msg,
        parse_param_list,
        sanitize_ident,
        split_inline_comment,
        split_top_level_args,
    )
except ImportError:
    from validator import (  # type: ignore
        AbstractActionDef,
        AbstractTemplate,
        DecoratorBind,
        MemoryTracker,
        ParamDef,
        TriggerDef,
        UserFuncDef,
        msg,
        parse_param_list,
        sanitize_ident,
        split_inline_comment,
        split_top_level_args,
    )


class BlocksMixin:
    """Миксин для разбора блоков верхнего уровня: abstract, trigger и func."""

    def _prescan_triggers(self, lines: List[str]) -> None:
        """Предварительно регистрирует все объявления trigger, чтобы обработчики работали в любом месте файла."""
        for line in lines:
            code_part, _ = split_inline_comment(line)
            stripped = code_part.strip()
            m = re.match(r"^trigger\s+([A-Za-z_][A-Za-z0-9_-]*)\s*\(([^)]*)\)\s*:$", stripped)
            if m:
                self.known_trigger_names.add(m.group(1))

    def _render_prompt_parts(self, parts: List[str], context_map: Dict[str, str]) -> str:
        resolved: List[str] = []
        for part in parts:
            p = part.strip()
            if not p:
                continue
            if (p.startswith('"') and p.endswith('"')) or (p.startswith("'") and p.endswith("'")):
                resolved.append(p[1:-1])
            else:
                ident = sanitize_ident(p)
                if ident in context_map:
                    val = context_map[ident]
                    if (val.startswith('"') and val.endswith('"')) or (
                        val.startswith("'") and val.endswith("'")
                    ):
                        resolved.append(val[1:-1])
                    else:
                        resolved.append(val)
                elif ident in self.global_literals:
                    resolved.append(self.global_literals[ident])
                else:
                    resolved.append(f"<{ident}>")
        joined = " ".join(x.strip() for x in resolved if x.strip())
        return re.sub(r"\s{2,}", " ", joined).strip()

    def _compile_abstract_action_body(
        self,
        raw_lines: List[str],
        act_params: List[ParamDef],
        tpl_params: List[ParamDef],
        cond_text: str,
        start_line_num: int,
    ) -> List[str]:
        """Компилирует тело действия внутри abstract в реальный C++ (включая print, if и arg)."""
        saved_vars = self.declared_vars.copy()
        saved_consts = self.const_vars.copy()
        saved_stacks = self.stack_arrays.copy()
        saved_tracker = self.mem_tracker

        for p in tpl_params:
            self.declared_vars[p.name] = "auto"
        for p in act_params:
            self.declared_vars[p.name] = "auto"
        self.mem_tracker = MemoryTracker(lang=self.lang)

        compiled: List[str] = []
        if cond_text:
            compiled.append(f"        // [AI_CONTEXT: {cond_text}]")

        indented_fake = [f"        {ln}" for ln in raw_lines]
        parsed_body, _ = self.parse_statements(
            indented_fake,
            0,
            8,
            "        ",
            allow_return=False,
            in_trigger=False,
        )
        compiled.extend(parsed_body)

        self.declared_vars = saved_vars
        self.const_vars = saved_consts
        self.stack_arrays = saved_stacks
        self.mem_tracker = saved_tracker
        return compiled

    def parse_abstract_block(
        self,
        lines: List[str],
        start_idx: int,
        leading_comments: Optional[List[str]] = None,
    ) -> int:
        header_code, header_comment = split_inline_comment(lines[start_idx])
        header = header_code.strip()
        line_num = start_idx + 1

        m = re.match(r"^abstract\s+([A-Za-z_][A-Za-z0-9_-]*)\s*\(([^)]*)\)\s*:$", header)
        if not m:
            raise SyntaxError(msg(self.lang, "bad_abstract", line=line_num, header=header))

        raw_name = m.group(1)
        ident_name = sanitize_ident(raw_name)
        params = parse_param_list(m.group(2), line_num, lang=self.lang)
        base_indent = self._get_indent(lines[start_idx])

        condition_raw = ""
        condition_parts: List[str] = []
        actions: Dict[str, AbstractActionDef] = {}

        idx = start_idx + 1
        while idx < len(lines):
            raw = lines[idx]
            cur_line_num = idx + 1
            raw_no_comment, _ = split_inline_comment(raw)
            stripped = raw_no_comment.strip()

            if not stripped:
                idx += 1
                continue

            cur_indent = self._get_indent(raw)
            if cur_indent <= base_indent:
                break

            cond_m = re.match(r"^condition\s*\((.*)\)\s*;?$", stripped)
            if cond_m:
                condition_raw = cond_m.group(1).strip()
                condition_parts = split_top_level_args(condition_raw)
                idx += 1
                continue

            action_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*\(([^)]*)\)\s*:$", stripped)
            if action_m:
                act_raw = action_m.group(1)
                act_ident = sanitize_ident(act_raw)
                act_params = parse_param_list(action_m.group(2), cur_line_num, lang=self.lang)
                act_start_line = cur_line_num + 1

                act_body: List[str] = []
                idx += 1
                while idx < len(lines):
                    sub_raw = lines[idx]
                    sub_no_comment, _ = split_inline_comment(sub_raw)
                    sub_stripped = sub_no_comment.strip()
                    if not sub_stripped:
                        idx += 1
                        continue
                    if self._get_indent(sub_raw) <= cur_indent:
                        break
                    act_body.append(sub_stripped)
                    idx += 1

                cond_preview = self._render_prompt_parts(condition_parts, {})
                compiled_act = self._compile_abstract_action_body(
                    act_body, act_params, params, cond_preview, act_start_line
                )

                actions[act_raw] = AbstractActionDef(
                    raw_name=act_raw,
                    ident_name=act_ident,
                    params=act_params,
                    raw_body_lines=act_body,
                    compiled_body_lines=compiled_act,
                )
                continue

            raise SyntaxError(msg(self.lang, "unknown_stmt", line=cur_line_num, text=stripped))

        self.abstract_templates[raw_name] = AbstractTemplate(
            raw_name=raw_name,
            ident_name=ident_name,
            params=params,
            condition_raw=condition_raw,
            condition_parts=condition_parts,
            actions=actions,
            leading_comments=list(leading_comments) if leading_comments else [],
            header_comment=header_comment,
        )
        return idx

    def parse_trigger_block(
        self,
        lines: List[str],
        start_idx: int,
        leading_comments: Optional[List[str]] = None,
    ) -> int:
        header_code, header_comment = split_inline_comment(lines[start_idx])
        header = header_code.strip()
        line_num = start_idx + 1

        m = re.match(r"^trigger\s+([A-Za-z_][A-Za-z0-9_-]*)\s*\(([^)]*)\)\s*:$", header)
        if not m:
            raise SyntaxError(msg(self.lang, "bad_trigger", line=line_num, header=header))

        raw_name = m.group(1)
        ident_name = sanitize_ident(raw_name)
        params = parse_param_list(m.group(2), line_num, lang=self.lang)
        base_indent = self._get_indent(lines[start_idx])

        saved_vars = self.declared_vars.copy()
        saved_consts = self.const_vars.copy()
        saved_stacks = self.stack_arrays.copy()
        saved_tracker = self.mem_tracker
        saved_has_return = self._has_return_in_scope
        saved_in_trigger = self._in_trigger_def
        saved_loop_depth = self._loop_depth

        self.declared_vars = saved_vars.copy()
        for p in params:
            self.declared_vars[p.name] = "auto"
        self.const_vars = set(saved_consts)
        self.stack_arrays = set()
        self.mem_tracker = MemoryTracker(lang=self.lang)
        self._has_return_in_scope = False
        self._in_trigger_def = True
        self._loop_depth = 0

        body_lines, next_idx = self.parse_statements(
            lines,
            start_idx + 1,
            base_indent + 1,
            "    ",
            allow_return=True,
            in_trigger=True,
        )
        self.mem_tracker.verify_all_freed(msg(self.lang, "scope_trigger", name=raw_name))

        self.declared_vars = saved_vars
        self.const_vars = saved_consts
        self.stack_arrays = saved_stacks
        self.mem_tracker = saved_tracker
        self._has_return_in_scope = saved_has_return
        self._in_trigger_def = saved_in_trigger
        self._loop_depth = saved_loop_depth

        self.triggers[raw_name] = TriggerDef(
            raw_name=raw_name,
            ident_name=ident_name,
            params=params,
            body_lines=body_lines,
            leading_comments=list(leading_comments) if leading_comments else [],
            header_comment=header_comment,
        )
        self.known_trigger_names.add(raw_name)
        return next_idx

    def parse_func_block(
        self,
        lines: List[str],
        start_idx: int,
        leading_comments: Optional[List[str]] = None,
    ) -> int:
        header_code, header_comment = split_inline_comment(lines[start_idx])
        header = header_code.strip()
        line_num = start_idx + 1

        m = re.match(r"^func\s+([A-Za-z_][A-Za-z0-9_-]*)\s*\(([^)]*)\)\s*:$", header)
        if not m:
            raise SyntaxError(msg(self.lang, "bad_func", line=line_num, header=header))

        raw_name = m.group(1)
        ident_name = sanitize_ident(raw_name)
        params = parse_param_list(m.group(2), line_num, lang=self.lang)
        base_indent = self._get_indent(lines[start_idx])

        saved_vars = self.declared_vars.copy()
        saved_consts = self.const_vars.copy()
        saved_stacks = self.stack_arrays.copy()
        saved_tracker = self.mem_tracker
        saved_has_return = self._has_return_in_scope
        saved_loop_depth = self._loop_depth

        self.declared_vars = saved_vars.copy()
        for p in params:
            self.declared_vars[p.name] = "auto"
        self.const_vars = set(saved_consts)
        self.stack_arrays = set()
        self.mem_tracker = MemoryTracker(lang=self.lang)
        for p in params:
            if p.take:
                self.mem_tracker.alloc(p.name, is_array=False, elem_type="auto", line=line_num)
        self._has_return_in_scope = False
        self._loop_depth = 0

        decorators: List[DecoratorBind] = []
        local_values: Dict[str, str] = {}

        body_lines, next_idx = self.parse_statements(
            lines,
            start_idx + 1,
            base_indent + 1,
            "    ",
            allow_return=True,
            decorators_out=decorators,
            local_values_out=local_values,
        )
        self.mem_tracker.verify_all_freed(msg(self.lang, "scope_func", name=raw_name))
        has_return = self._has_return_in_scope

        self.declared_vars = saved_vars
        self.const_vars = saved_consts
        self.stack_arrays = saved_stacks
        self.mem_tracker = saved_tracker
        self._has_return_in_scope = saved_has_return
        self._loop_depth = saved_loop_depth

        if decorators:
            dec_summary = "; ".join(
                f"@{d.template_name}({', '.join(d.args_raw)})" for d in decorators
            )
            val_summary = "; ".join(f"{k}={v}" for k, v in local_values.items())
            param_str = ", ".join(p.name for p in params)
            inherit_meta = f"{raw_name}({param_str}) | {dec_summary} | {val_summary}"

            first_method = True
            for dec in decorators:
                tpl = self.abstract_templates.get(dec.template_name)
                if tpl is None:
                    raise SyntaxError(
                        msg(self.lang, "abstract_not_found", line=dec.line_num, name=dec.template_name)
                    )
                if len(dec.args_raw) != len(tpl.params):
                    raise SyntaxError(
                        msg(
                            self.lang,
                            "abstract_args_mismatch",
                            line=dec.line_num,
                            name=dec.template_name,
                            expected=len(tpl.params),
                            got=len(dec.args_raw),
                        )
                    )

                ctx_map: Dict[str, str] = {}
                for p_def, arg_val in zip(tpl.params, dec.args_raw):
                    ctx_map[p_def.name] = arg_val.strip()
                ctx_map.update(local_values)

                cond_text = self._render_prompt_parts(tpl.condition_parts, ctx_map)

                for act in tpl.actions.values():
                    method_raw = f"{raw_name}_{act.raw_name}"
                    method_ident = f"{ident_name}_{act.ident_name}"
                    method_body: List[str] = list(body_lines)

                    if cond_text:
                        self.ai_tasks_count += 1
                        method_body.append(f"    // [AI_CONTEXT: {cond_text}]")

                    for idx_stmt, stmt in enumerate(act.raw_body_lines):
                        arg_assign_m = re.match(
                            r"^([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*arg\s*\((.*)\)\s*;?$",
                            stmt,
                        )
                        arg_call_m = re.match(r"^arg\s*\((.*)\)\s*;?$", stmt)
                        if arg_assign_m:
                            target_var = sanitize_ident(arg_assign_m.group(1))
                            prompt_parts = split_top_level_args(arg_assign_m.group(2))
                            task_text = self._render_prompt_parts(prompt_parts, ctx_map)
                            self.ai_tasks_count += 1
                            method_body.append(f"    // [AI_TASK: {task_text} -> <{target_var}>]")
                            method_body.append(f"    auto {target_var} = 0; // AI_FILL")
                        elif arg_call_m:
                            prompt_parts = split_top_level_args(arg_call_m.group(1))
                            task_text = self._render_prompt_parts(prompt_parts, ctx_map)
                            self.ai_tasks_count += 1
                            method_body.append(f"    // [AI_TASK: {task_text}]")
                        else:
                            compiled_sub, _ = self.parse_statements([f"    {stmt}"], 0, 4, "    ")
                            method_body.extend(compiled_sub)

                    self.user_funcs[method_raw] = UserFuncDef(
                        raw_name=method_raw,
                        ident_name=method_ident,
                        params=[],
                        has_return=False,
                        body=method_body,
                        leading_comments=list(leading_comments) if (first_method and leading_comments) else [],
                        header_comment=header_comment if first_method else "",
                        inherit_meta=inherit_meta if first_method else "__skip__",
                    )
                    first_method = False
        else:
            self.user_funcs[raw_name] = UserFuncDef(
                raw_name=raw_name,
                ident_name=ident_name,
                params=params,
                has_return=has_return,
                body=body_lines,
                leading_comments=list(leading_comments) if leading_comments else [],
                header_comment=header_comment,
            )

        return next_idx
