from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

try:
    from langs.genCpp.lang.validator import (
        KEYWORDS_AND_BUILTINS,
        DecoratorBind,
        MemoryTracker,
        TriggerHandler,
        append_comment,
        msg,
        sanitize_ident,
        split_inline_comment,
        split_top_level_args,
        unify_element_types,
    )
except ImportError:
    from validator import (  # type: ignore
        KEYWORDS_AND_BUILTINS,
        DecoratorBind,
        MemoryTracker,
        TriggerHandler,
        append_comment,
        msg,
        sanitize_ident,
        split_inline_comment,
        split_top_level_args,
        unify_element_types,
    )


class StatementsMixin:
    """Миксин для построчного разбора инструкций и составных операторов."""

    def _get_indent(self, line: str) -> int:
        expanded = line.replace("\t", "    ")
        return len(expanded) - len(expanded.lstrip(" "))

    def _parse_block_body(
        self,
        lines: List[str],
        open_idx: int,
        cur_indent: int,
        target_indent: str,
        allow_return: bool,
        in_trigger: bool = False,
    ) -> Tuple[List[str], int]:
        return self.parse_statements(
            lines,
            open_idx + 1,
            cur_indent + 1,
            target_indent + "    ",
            allow_return=allow_return,
            in_trigger=in_trigger,
        )

    def parse_statements(
        self,
        lines: List[str],
        start_idx: int,
        base_indent: int,
        target_indent: str,
        allow_return: bool = False,
        in_trigger: bool = False,
        decorators_out: Optional[List[DecoratorBind]] = None,
        local_values_out: Optional[Dict[str, str]] = None,
    ) -> Tuple[List[str], int]:
        out: List[str] = []
        pending_comments: List[str] = []
        idx = start_idx

        while idx < len(lines):
            raw = lines[idx]
            raw_trimmed = raw.strip()
            line_num = idx + 1

            if not raw_trimmed:
                if base_indent == 0 and pending_comments:
                    out.extend(f"{target_indent}{c}" for c in pending_comments)
                    pending_comments.clear()
                idx += 1
                continue

            cur_indent = self._get_indent(raw)
            if cur_indent < base_indent:
                break

            if raw_trimmed.startswith(("//", "#")):
                comment_txt = (
                    raw_trimmed
                    if raw_trimmed.startswith("//")
                    else (f"// {raw_trimmed[1:].lstrip()}" if raw_trimmed[1:].strip() else "//")
                )
                if base_indent == 0:
                    pending_comments.append(comment_txt)
                else:
                    out.append(f"{target_indent}{comment_txt}")
                idx += 1
                continue

            code_part, inline_comment = split_inline_comment(raw)
            stripped = code_part.strip()
            if not stripped:
                idx += 1
                continue

            if stripped.startswith("abstract "):
                if base_indent > 0:
                    raise SyntaxError(msg(self.lang, "nested_abstract", line=line_num))
                block_comments = pending_comments
                pending_comments = []
                idx = self.parse_abstract_block(lines, idx, leading_comments=block_comments)
                continue

            if stripped.startswith("trigger "):
                if base_indent > 0:
                    raise SyntaxError(msg(self.lang, "nested_trigger", line=line_num))
                block_comments = pending_comments
                pending_comments = []
                idx = self.parse_trigger_block(lines, idx, leading_comments=block_comments)
                continue

            if stripped.startswith("func "):
                if base_indent > 0:
                    raise SyntaxError(msg(self.lang, "nested_func", line=line_num))
                block_comments = pending_comments
                pending_comments = []
                idx = self.parse_func_block(lines, idx, leading_comments=block_comments)
                continue

            dec_m = re.match(r"^@([A-Za-z_][A-Za-z0-9_-]*)\s*\((.*)\)\s*;?$", stripped)
            if dec_m:
                if decorators_out is None:
                    raise SyntaxError(msg(self.lang, "decorator_outside_func", line=line_num))
                tpl_name = dec_m.group(1)
                args_str = dec_m.group(2).strip()
                args_raw = split_top_level_args(args_str) if args_str else []
                decorators_out.append(
                    DecoratorBind(template_name=tpl_name, args_raw=args_raw, line_num=line_num)
                )
                idx += 1
                continue

            trig_handler_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*\((.*)\)\s*:$", stripped)
            if trig_handler_m:
                trig_raw = trig_handler_m.group(1)
                if trig_raw not in self.triggers and trig_raw not in self.known_trigger_names:
                    raise SyntaxError(msg(self.lang, "trigger_not_found", line=line_num, name=trig_raw))

                trig_ident = (
                    self.triggers[trig_raw].ident_name
                    if trig_raw in self.triggers
                    else sanitize_ident(trig_raw)
                )
                args_str = trig_handler_m.group(2).strip()
                args_list = split_top_level_args(args_str) if args_str else []
                formatted_args = [self.format_expr(a, line_num)[0] for a in args_list]

                block_comments = pending_comments
                pending_comments = []

                handler_body, next_idx = self._parse_block_body(
                    lines,
                    idx,
                    cur_indent,
                    "    ",
                    allow_return=False,
                    in_trigger=False,
                )

                if base_indent == 0:
                    self.trigger_handlers.append(
                        TriggerHandler(
                            trigger_raw_name=trig_raw,
                            trigger_ident_name=trig_ident,
                            args_formatted=formatted_args,
                            body_lines=handler_body,
                            leading_comments=block_comments,
                            header_comment=inline_comment,
                        )
                    )
                else:
                    open_line = self.generator.emit_if_open(
                        target_indent, f"({trig_ident}({', '.join(formatted_args)}))"
                    )
                    out.append(append_comment(open_line, inline_comment))
                    out.extend(handler_body)
                    out.append(self.generator.emit_block_close(target_indent))

                idx = next_idx
                continue

            const_m = re.match(r"^const\s+([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*(.+?)\s*;?$", stripped)
            if const_m:
                c_name = sanitize_ident(const_m.group(1))
                if c_name in self.const_vars or c_name in self.declared_vars:
                    raise SyntaxError(msg(self.lang, "const_reassign", line=line_num, name=c_name))
                rhs_raw = const_m.group(2).strip()
                rhs_code, inferred_t = self.format_expr(rhs_raw, line_num)
                self.declared_vars[c_name] = inferred_t
                self.const_vars.add(c_name)
                if base_indent == 0:
                    self.global_literals[c_name] = rhs_raw
                emitted = self.generator.emit_const_decl(
                    "" if base_indent == 0 else target_indent, inferred_t, c_name, rhs_code
                )
                if base_indent == 0:
                    if pending_comments:
                        self.top_level_consts.extend(pending_comments)
                        pending_comments.clear()
                    self.top_level_consts.append(append_comment(emitted, inline_comment))
                else:
                    out.append(append_comment(emitted, inline_comment))
                idx += 1
                continue

            assign_m = re.match(r"^([A-Za-z_][A-Za-z0-9_.\[\]-]*)\s*=\s*(.+?)\s*;?$", stripped)
            if assign_m:
                lhs_raw = assign_m.group(1)
                rhs_raw = assign_m.group(2).strip()
                is_compound_lhs = "." in lhs_raw or "[" in lhs_raw
                root_ident = sanitize_ident(re.split(r"[.\[]", lhs_raw, maxsplit=1)[0])

                if root_ident in self.const_vars:
                    raise SyntaxError(msg(self.lang, "const_reassign", line=line_num, name=root_ident))

                if local_values_out is not None and not is_compound_lhs:
                    local_values_out[root_ident] = rhs_raw

                rhs_code, inferred_type = self.format_expr(rhs_raw, line_num)

                if is_compound_lhs:
                    if pending_comments:
                        out.extend(f"{target_indent}{c}" for c in pending_comments)
                        pending_comments.clear()
                    self.mem_tracker.check_readable(root_ident, line_num)
                    lhs_code, _ = self.format_expr(lhs_raw, line_num)
                    emitted = self.generator.emit_assign(target_indent, lhs_code, rhs_code)
                elif root_ident in self.declared_vars:
                    if pending_comments:
                        out.extend(f"{target_indent}{c}" for c in pending_comments)
                        pending_comments.clear()
                    emitted = self.generator.emit_assign(target_indent, root_ident, rhs_code)
                else:
                    self.declared_vars[root_ident] = inferred_type
                    if base_indent == 0:
                        self.global_literals[root_ident] = rhs_raw
                        if pending_comments:
                            self.top_level_globals.extend(pending_comments)
                            pending_comments.clear()
                        global_decl = self.generator.emit_var_decl("", inferred_type, root_ident, rhs_code)
                        self.top_level_globals.append(append_comment(global_decl, inline_comment))
                        idx += 1
                        continue
                    emitted = self.generator.emit_var_decl(target_indent, inferred_type, root_ident, rhs_code)
                out.append(append_comment(emitted, inline_comment))
                idx += 1
                continue

            if pending_comments:
                out.extend(f"{target_indent}{c}" for c in pending_comments)
                pending_comments.clear()

            if in_trigger and stripped in ("true", "true;"):
                emitted = self.generator.emit_return(target_indent, "true")
                out.append(append_comment(emitted, inline_comment))
                idx += 1
                continue

            if in_trigger and stripped in ("false", "false;"):
                emitted = self.generator.emit_return(target_indent, "false")
                out.append(append_comment(emitted, inline_comment))
                idx += 1
                continue

            arg_stmt_m = re.match(r"^arg\s*\((.*)\)\s*;?$", stripped)
            if arg_stmt_m:
                parts = split_top_level_args(arg_stmt_m.group(1))
                prompt_text = self._render_prompt_parts(parts, local_values_out or {})
                self.ai_tasks_count += 1
                out.append(append_comment(f"{target_indent}// [AI_TASK: {prompt_text}]", inline_comment))
                idx += 1
                continue

            if stripped in ("break", "break;"):
                if self._loop_depth <= 0:
                    raise SyntaxError(msg(self.lang, "break_outside_loop", line=line_num))
                out.append(append_comment(self.generator.emit_break(target_indent), inline_comment))
                idx += 1
                continue

            if stripped in ("continue", "continue;"):
                if self._loop_depth <= 0:
                    raise SyntaxError(msg(self.lang, "continue_outside_loop", line=line_num))
                out.append(append_comment(self.generator.emit_continue(target_indent), inline_comment))
                idx += 1
                continue

            ret_m = re.match(r"^return(?:\s+(.+?))?\s*;?$", stripped)
            if ret_m:
                if not allow_return:
                    raise SyntaxError(msg(self.lang, "return_only_func", line=line_num))
                self._has_return_in_scope = True
                expr_raw = ret_m.group(1)
                if expr_raw:
                    expr_code, _ = self.format_expr(expr_raw, line_num)
                    emitted = self.generator.emit_return(target_indent, expr_code)
                else:
                    emitted = self.generator.emit_return(target_indent, None)
                out.append(append_comment(emitted, inline_comment))
                idx += 1
                continue

            if stripped.startswith("import "):
                self.parse_import(stripped, line_num)
                if inline_comment:
                    out.append(f"{target_indent}{inline_comment}")
                idx += 1
                continue

            if stripped.startswith("from "):
                self.parse_from_import(stripped, line_num)
                if inline_comment:
                    out.append(f"{target_indent}{inline_comment}")
                idx += 1
                continue

            stack_m = re.match(r"^stack\s+([A-Za-z_][A-Za-z0-9_-]*)\s*\[(.+?)\]\s*=\s*(.+?)\s*;?$", stripped)
            if stack_m:
                var_name = sanitize_ident(stack_m.group(1))
                size_raw = stack_m.group(2).strip()
                rhs_raw = stack_m.group(3).strip()
                if not re.match(r"^\d+$", size_raw) or int(size_raw) <= 0:
                    raise SyntaxError(msg(self.lang, "stack_size_invalid", line=line_num, name=var_name))
                size_int = int(size_raw)

                if rhs_raw.startswith("[") and rhs_raw.endswith("]"):
                    inner = rhs_raw[1:-1].strip()
                    raw_items = split_top_level_args(inner) if inner else []
                    if len(raw_items) != size_int:
                        raise SyntaxError(
                            msg(
                                self.lang,
                                "stack_init_mismatch",
                                line=line_num,
                                name=var_name,
                                got=len(raw_items),
                                size=size_int,
                            )
                        )
                    formatted_items: List[str] = []
                    elem_types: List[str] = []
                    for it in raw_items:
                        c_code, c_t = self.format_expr(it, line_num)
                        formatted_items.append(c_code)
                        elem_types.append(c_t)
                    elem_type = unify_element_types(elem_types)
                    if elem_type == "auto":
                        elem_type = "int"
                    emitted = self.generator.emit_stack_array_list(
                        target_indent, var_name, elem_type, size_raw, formatted_items
                    )
                    self.declared_vars[var_name] = f"std::array<{elem_type}, {size_raw}>"
                    self.stack_arrays.add(var_name)
                    out.append(append_comment(emitted, inline_comment))
                else:
                    fill_code, elem_type = self.format_expr(rhs_raw, line_num)
                    if elem_type == "auto":
                        elem_type = "int"
                    emitted_lines = self.generator.emit_stack_array_fill(
                        target_indent, var_name, elem_type, size_raw, fill_code
                    )
                    self.declared_vars[var_name] = f"std::array<{elem_type}, {size_raw}>"
                    self.stack_arrays.add(var_name)
                    if emitted_lines:
                        emitted_lines[0] = append_comment(emitted_lines[0], inline_comment)
                    out.extend(emitted_lines)
                idx += 1
                continue

            if stripped.startswith("stack "):
                raise SyntaxError(msg(self.lang, "bad_stack", line=line_num))

            alloc_m = re.match(r"^(?:alloc|ALLOC)\s+([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*(.+?)\s*;?$", stripped)
            if alloc_m:
                var_name = sanitize_ident(alloc_m.group(1))
                rhs = alloc_m.group(2).strip()

                file_m = re.match(r"^file\s*\((.*)\)$", rhs)
                arr_m = re.match(r"^([A-Za-z_][A-Za-z0-9_:<>*]*)\s*\[(.+)\]$", rhs)
                obj_m = re.match(r"^([A-Za-z_][A-Za-z0-9_:<>*]*)\s*\((.*)\)$", rhs)

                if file_m:
                    args_str = file_m.group(1).strip()
                    args_list = split_top_level_args(args_str) if args_str else []
                    if not (1 <= len(args_list) <= 2):
                        raise SyntaxError(msg(self.lang, "file_args", line=line_num, count=len(args_list)))
                    path_code, _ = self.format_expr(args_list[0], line_num)
                    mode_raw = args_list[1] if len(args_list) == 2 else '"r"'
                    self.mem_tracker.alloc(var_name, is_array=False, elem_type="file", line=line_num)
                    line_code, f_type = self.generator.emit_alloc_file(
                        target_indent, var_name, path_code, mode_raw
                    )
                    self.declared_vars[var_name] = f_type
                    out.append(append_comment(line_code, inline_comment))
                elif arr_m:
                    elem_type = arr_m.group(1).strip()
                    size_code, _ = self.format_expr(arr_m.group(2), line_num)
                    self.mem_tracker.alloc(var_name, is_array=True, elem_type=elem_type, line=line_num)
                    line_code, ptr_type = self.generator.emit_alloc_array(
                        target_indent, var_name, elem_type, size_code
                    )
                    self.declared_vars[var_name] = ptr_type
                    out.append(append_comment(line_code, inline_comment))
                elif obj_m and obj_m.group(1) not in KEYWORDS_AND_BUILTINS:
                    elem_type = obj_m.group(1).strip()
                    args_str = obj_m.group(2).strip()
                    args_list = split_top_level_args(args_str) if args_str else []
                    formatted_args = [self.format_expr(a, line_num)[0] for a in args_list]
                    self.mem_tracker.alloc(var_name, is_array=False, elem_type=elem_type, line=line_num)
                    line_code, ptr_type = self.generator.emit_alloc_obj(
                        target_indent, var_name, elem_type, formatted_args
                    )
                    self.declared_vars[var_name] = ptr_type
                    out.append(append_comment(line_code, inline_comment))
                else:
                    rhs_code, inferred_t = self.format_expr(rhs, line_num)
                    elem_type = inferred_t if inferred_t != "auto" else "int"
                    self.mem_tracker.alloc(var_name, is_array=False, elem_type=elem_type, line=line_num)
                    line_code, ptr_type = self.generator.emit_alloc_value(
                        target_indent, var_name, elem_type, rhs_code
                    )
                    self.declared_vars[var_name] = ptr_type
                    out.append(append_comment(line_code, inline_comment))
                idx += 1
                continue

            free_m = re.match(r"^(?:free|FREE)\s+([A-Za-z_][A-Za-z0-9_-]*)\s*;?$", stripped)
            if free_m:
                var_name = sanitize_ident(free_m.group(1))
                if var_name in self.const_vars:
                    raise SyntaxError(msg(self.lang, "free_const", line=line_num, name=var_name))
                if var_name in self.stack_arrays:
                    raise SyntaxError(msg(self.lang, "free_stack", line=line_num, name=var_name))

                is_array, elem_type = self.mem_tracker.free(var_name, line_num)
                try:
                    emitted_lines = self.generator.emit_free(target_indent, var_name, is_array, elem_type=elem_type)
                except TypeError:
                    emitted_lines = self.generator.emit_free(target_indent, var_name, is_array)
                if emitted_lines:
                    emitted_lines[0] = append_comment(emitted_lines[0], inline_comment)
                out.extend(emitted_lines)
                idx += 1
                continue

            print_m = re.match(r"^print\s*\((.*)\)\s*;?$", stripped)
            if print_m:
                args_raw = print_m.group(1).strip()
                if not args_raw:
                    emitted = self.generator.emit_print(target_indent, [])
                else:
                    args_list = split_top_level_args(args_raw)
                    formatted_parts: List[str] = []
                    for a in args_list:
                        a_s = a.strip()
                        if (a_s.startswith('f"') and a_s.endswith('"')) or (
                            a_s.startswith("f'") and a_s.endswith("'")
                        ):
                            formatted_parts.extend(self._expand_fstring(a_s[2:-1], line_num))
                        else:
                            formatted_parts.append(self.format_expr(a_s, line_num)[0])
                    emitted = self.generator.emit_print(target_indent, formatted_parts)
                out.append(append_comment(emitted, inline_comment))
                idx += 1
                continue

            input_m = re.match(r"^input\s*\((.*)\)\s*;?$", stripped)
            if input_m:
                args_raw = input_m.group(1).strip()
                emitted_chunk: List[str] = []
                if not args_raw:
                    emitted_chunk.extend(self.generator.emit_input_empty(target_indent))
                else:
                    args_list = split_top_level_args(args_raw)
                    for arg in args_list:
                        if (arg.startswith('"') and arg.endswith('"')) or (
                            arg.startswith("'") and arg.endswith("'")
                        ):
                            prompt_code, _ = self.format_expr(arg, line_num)
                            emitted_chunk.extend(self.generator.emit_input_prompt(target_indent, prompt_code))
                        else:
                            var_name = sanitize_ident(arg)
                            if var_name in self.const_vars:
                                raise SyntaxError(msg(self.lang, "const_reassign", line=line_num, name=var_name))
                            self.mem_tracker.check_readable(var_name, line_num)
                            is_new = var_name not in self.declared_vars
                            lines_emitted, str_type = self.generator.emit_input_var(
                                target_indent, var_name, is_new
                            )
                            if is_new:
                                self.declared_vars[var_name] = str_type
                            emitted_chunk.extend(lines_emitted)
                if emitted_chunk:
                    emitted_chunk[0] = append_comment(emitted_chunk[0], inline_comment)
                out.extend(emitted_chunk)
                idx += 1
                continue

            while_m = re.match(r"^while\s+(.+)\s*:$", stripped)
            if while_m:
                cond_code, _ = self.format_condition(while_m.group(1), line_num)
                before_loop = self.mem_tracker.clone()
                open_line = self.generator.emit_while_open(target_indent, cond_code)
                out.append(append_comment(open_line, inline_comment))
                self._loop_depth += 1
                try:
                    body_lines, next_idx = self._parse_block_body(
                        lines,
                        idx,
                        cur_indent,
                        target_indent,
                        allow_return=allow_return,
                        in_trigger=in_trigger,
                    )
                finally:
                    self._loop_depth -= 1
                out.extend(body_lines)
                out.append(self.generator.emit_block_close(target_indent))
                self.mem_tracker = MemoryTracker.verify_loop_invariance(
                    before_loop, self.mem_tracker, line_num
                )
                idx = next_idx
                continue

            for_range_m = re.match(
                r"^for\s+([A-Za-z_][A-Za-z0-9_-]*)\s+in\s+range\s*\((.+)\)\s*:$",
                stripped,
            )
            if for_range_m:
                loop_var = sanitize_ident(for_range_m.group(1))
                range_args_raw = split_top_level_args(for_range_m.group(2))
                if not (1 <= len(range_args_raw) <= 3):
                    raise SyntaxError(
                        msg(self.lang, "range_args", line=line_num, count=len(range_args_raw))
                    )

                formatted_r_args = [self.format_expr(a, line_num)[0] for a in range_args_raw]
                if len(formatted_r_args) == 1:
                    r_start, r_stop, r_step = "0", formatted_r_args[0], None
                elif len(formatted_r_args) == 2:
                    r_start, r_stop, r_step = formatted_r_args[0], formatted_r_args[1], None
                else:
                    r_start, r_stop, r_step = (
                        formatted_r_args[0],
                        formatted_r_args[1],
                        formatted_r_args[2],
                    )

                prev_var_type = self.declared_vars.get(loop_var)
                self.declared_vars[loop_var] = self.generator.int_type()

                before_loop = self.mem_tracker.clone()
                open_line = self.generator.emit_for_range_open(
                    target_indent, loop_var, r_start, r_stop, r_step
                )
                out.append(append_comment(open_line, inline_comment))
                self._loop_depth += 1
                try:
                    body_lines, next_idx = self._parse_block_body(
                        lines,
                        idx,
                        cur_indent,
                        target_indent,
                        allow_return=allow_return,
                        in_trigger=in_trigger,
                    )
                finally:
                    self._loop_depth -= 1
                out.extend(body_lines)
                out.append(self.generator.emit_block_close(target_indent))

                if prev_var_type is None:
                    self.declared_vars.pop(loop_var, None)
                else:
                    self.declared_vars[loop_var] = prev_var_type

                self.mem_tracker = MemoryTracker.verify_loop_invariance(
                    before_loop, self.mem_tracker, line_num
                )
                idx = next_idx
                continue

            for_each_m = re.match(
                r"^for\s+([A-Za-z_][A-Za-z0-9_-]*)\s+in\s+(.+?)\s*:$",
                stripped,
            )
            if for_each_m:
                loop_var = sanitize_ident(for_each_m.group(1))
                iter_code, _ = self.format_expr(for_each_m.group(2), line_num)

                prev_var_type = self.declared_vars.get(loop_var)
                self.declared_vars[loop_var] = "auto"

                before_loop = self.mem_tracker.clone()
                open_line = self.generator.emit_for_each_open(target_indent, loop_var, iter_code)
                out.append(append_comment(open_line, inline_comment))
                self._loop_depth += 1
                try:
                    body_lines, next_idx = self._parse_block_body(
                        lines,
                        idx,
                        cur_indent,
                        target_indent,
                        allow_return=allow_return,
                        in_trigger=in_trigger,
                    )
                finally:
                    self._loop_depth -= 1
                out.extend(body_lines)
                out.append(self.generator.emit_block_close(target_indent))

                if prev_var_type is None:
                    self.declared_vars.pop(loop_var, None)
                else:
                    self.declared_vars[loop_var] = prev_var_type

                self.mem_tracker = MemoryTracker.verify_loop_invariance(
                    before_loop, self.mem_tracker, line_num
                )
                idx = next_idx
                continue

            if stripped.startswith("elif ") and stripped.endswith(":"):
                raise SyntaxError(msg(self.lang, "elif_without_if", line=line_num))

            if_m = re.match(r"^if\s+(.+)\s*:$", stripped)
            if if_m:
                cond_code, _ = self.format_condition(if_m.group(1), line_num)

                base_tracker = self.mem_tracker
                branch_trackers: List[MemoryTracker] = []

                if_tracker = base_tracker.clone()
                self.mem_tracker = if_tracker
                open_line = self.generator.emit_if_open(target_indent, cond_code)
                out.append(append_comment(open_line, inline_comment))
                body_lines, next_idx = self._parse_block_body(
                    lines,
                    idx,
                    cur_indent,
                    target_indent,
                    allow_return=allow_return,
                    in_trigger=in_trigger,
                )
                out.extend(body_lines)
                out.append(self.generator.emit_block_close(target_indent))
                branch_trackers.append(if_tracker)
                idx = next_idx

                while idx < len(lines):
                    next_raw = lines[idx]
                    next_code, next_comment = split_inline_comment(next_raw)
                    next_st = next_code.strip()
                    elif_m = re.match(r"^elif\s+(.+)\s*:$", next_st)
                    if elif_m and self._get_indent(next_raw) == cur_indent:
                        elif_line_num = idx + 1
                        elif_tracker = base_tracker.clone()
                        self.mem_tracker = elif_tracker
                        elif_cond, _ = self.format_condition(elif_m.group(1), elif_line_num)
                        elif_open = self.generator.emit_elif_open(target_indent, elif_cond)
                        out.append(append_comment(elif_open, next_comment))
                        elif_lines, after_elif_idx = self._parse_block_body(
                            lines,
                            idx,
                            cur_indent,
                            target_indent,
                            allow_return=allow_return,
                            in_trigger=in_trigger,
                        )
                        out.extend(elif_lines)
                        out.append(self.generator.emit_block_close(target_indent))
                        branch_trackers.append(elif_tracker)
                        idx = after_elif_idx
                    else:
                        break

                has_else = False
                if idx < len(lines):
                    next_raw = lines[idx]
                    next_code, next_comment = split_inline_comment(next_raw)
                    if next_code.strip() == "else:" and self._get_indent(next_raw) == cur_indent:
                        has_else = True
                        else_tracker = base_tracker.clone()
                        self.mem_tracker = else_tracker
                        else_open = self.generator.emit_else_open(target_indent)
                        out.append(append_comment(else_open, next_comment))
                        else_lines, after_else_idx = self._parse_block_body(
                            lines,
                            idx,
                            cur_indent,
                            target_indent,
                            allow_return=allow_return,
                            in_trigger=in_trigger,
                        )
                        out.extend(else_lines)
                        out.append(self.generator.emit_block_close(target_indent))
                        branch_trackers.append(else_tracker)
                        idx = after_else_idx

                if not has_else:
                    branch_trackers.append(base_tracker.clone())

                merged_tracker = branch_trackers[0]
                for bt in branch_trackers[1:]:
                    merged_tracker = MemoryTracker.merge_branches(merged_tracker, bt, line_num)
                self.mem_tracker = merged_tracker
                continue

            short_list_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*\[(.+)\]\s*;?$", stripped)
            if short_list_m:
                var_name = sanitize_ident(short_list_m.group(1))
                if var_name in self.const_vars:
                    raise SyntaxError(msg(self.lang, "const_reassign", line=line_num, name=var_name))
                rhs_code, inferred_type = self.format_expr(f"[{short_list_m.group(2)}]", line_num)
                if var_name in self.declared_vars:
                    emitted = self.generator.emit_assign(target_indent, var_name, rhs_code)
                else:
                    self.declared_vars[var_name] = inferred_type
                    emitted = self.generator.emit_var_decl(target_indent, inferred_type, var_name, rhs_code)
                out.append(append_comment(emitted, inline_comment))
                idx += 1
                continue

            aug_m = re.match(
                r"^([A-Za-z_][A-Za-z0-9_.\[\]-]*)\s*(\+=|-=|\*=|/=|%=|&=|\|=|\^=|<<=|>>=)\s*(.+?)\s*;?$",
                stripped,
            )
            if aug_m:
                lhs_raw = aug_m.group(1)
                op = aug_m.group(2)
                rhs_raw = aug_m.group(3)
                root_ident = sanitize_ident(re.split(r"[.\[]", lhs_raw, maxsplit=1)[0])
                if root_ident in self.const_vars:
                    raise SyntaxError(msg(self.lang, "const_reassign", line=line_num, name=root_ident))
                if root_ident not in self.declared_vars:
                    raise SyntaxError(msg(self.lang, "undeclared_aug", line=line_num, name=root_ident, op=op))
                self.mem_tracker.check_readable(root_ident, line_num)
                lhs_code, _ = self.format_expr(lhs_raw, line_num)
                rhs_code, _ = self.format_expr(rhs_raw, line_num)
                emitted = self.generator.emit_aug_assign(target_indent, lhs_code, op, rhs_code)
                out.append(append_comment(emitted, inline_comment))
                idx += 1
                continue

            standalone_call_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*\((.*)\)\s*;?$", stripped)
            if standalone_call_m:
                expr_code, _ = self.format_expr(stripped.rstrip(";"), line_num)
                emitted = self.generator.emit_standalone_call(target_indent, expr_code)
                out.append(append_comment(emitted, inline_comment))
                idx += 1
                continue

            raise SyntaxError(msg(self.lang, "unknown_stmt", line=line_num, text=stripped))

        if pending_comments:
            out.extend(f"{target_indent}{c}" for c in pending_comments)

        return out, idx
