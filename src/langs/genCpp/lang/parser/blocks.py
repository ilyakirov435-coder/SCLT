from __future__ import annotations

import re
from typing import List, Optional

try:
    from langs.genCpp.lang.validator import (
        MemoryTracker,
        ParamDef,
        TriggerDef,
        UserFuncDef,
        msg,
        parse_param_list,
        sanitize_ident,
        split_inline_comment,
    )
except ImportError:
    from validator import (  # type: ignore
        MemoryTracker,
        ParamDef,
        TriggerDef,
        UserFuncDef,
        msg,
        parse_param_list,
        sanitize_ident,
        split_inline_comment,
    )


class BlocksMixin:
    """Миксин для разбора блоков верхнего уровня: trigger и func."""

    def _prescan_triggers(self, lines: List[str]) -> None:
        """Предварительно регистрирует все объявления trigger, чтобы обработчики работали в любом месте файла."""
        for line in lines:
            code_part, _ = split_inline_comment(line)
            stripped = code_part.strip()
            m = re.match(r"^trigger\s+([A-Za-z_][A-Za-z0-9_-]*)\s*\(([^)]*)\)\s*:$", stripped)
            if m:
                self.known_trigger_names.add(m.group(1))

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

        body_lines, next_idx = self.parse_statements(
            lines,
            start_idx + 1,
            base_indent + 1,
            "    ",
            allow_return=True,
        )
        self.mem_tracker.verify_all_freed(msg(self.lang, "scope_func", name=raw_name))
        has_return = self._has_return_in_scope

        self.declared_vars = saved_vars
        self.const_vars = saved_consts
        self.stack_arrays = saved_stacks
        self.mem_tracker = saved_tracker
        self._has_return_in_scope = saved_has_return
        self._loop_depth = saved_loop_depth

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