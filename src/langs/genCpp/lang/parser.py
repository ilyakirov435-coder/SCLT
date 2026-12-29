from __future__ import annotations

import importlib
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


def _resolve_program_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    here = Path(__file__).resolve().parent
    if here.name == "lang" and here.parent.parent.name == "langs":
        return here.parent.parent.parent
    if here.parent.name == "langs":
        return here.parent.parent
    return here


PROGRAM_DIR = _resolve_program_dir()
if str(PROGRAM_DIR) not in sys.path:
    sys.path.insert(0, str(PROGRAM_DIR))

try:
    from langs.genCpp.lang.validator import (
        KEYWORDS_AND_BUILTINS,
        AbstractActionDef,
        AbstractTemplate,
        DecoratorBind,
        MemoryTracker,
        ParamDef,
        TriggerDef,
        TriggerHandler,
        UserFuncDef,
        append_comment,
        is_ai_prompt_paren,
        msg,
        normalize_lang,
        parse_param_list,
        replace_logical_operators,
        sanitize_ident,
        split_inline_comment,
        split_top_level_args,
        unify_element_types,
    )
except ImportError:
    from validator import (  # type: ignore
        KEYWORDS_AND_BUILTINS,
        AbstractActionDef,
        AbstractTemplate,
        DecoratorBind,
        MemoryTracker,
        ParamDef,
        TriggerDef,
        TriggerHandler,
        UserFuncDef,
        append_comment,
        is_ai_prompt_paren,
        msg,
        normalize_lang,
        parse_param_list,
        replace_logical_operators,
        sanitize_ident,
        split_inline_comment,
        split_top_level_args,
        unify_element_types,
    )


def load_generator(gen_module_name: str = "genCpp", lang: str = "eng") -> Any:
    norm_lang = normalize_lang(lang)
    clean_pkg = gen_module_name.strip()
    if clean_pkg.endswith(".py"):
        clean_pkg = clean_pkg[:-3]

    candidates = [
        f"langs.{clean_pkg}.lang.compiler",
        f"langs.{clean_pkg}.lang.{clean_pkg}",
        f"langs.{clean_pkg}.lang.generator",
        f"langs.{clean_pkg}.compiler",
        f"langs.{clean_pkg}.{clean_pkg}",
        f"langs.{clean_pkg}.generator",
        f"langs.{clean_pkg}",
    ]
    last_err: Optional[Exception] = None
    for mod_path in candidates:
        try:
            module = importlib.import_module(mod_path)
        except ModuleNotFoundError as exc:
            last_err = exc
            continue
        if hasattr(module, "create_generator"):
            try:
                return module.create_generator(lang=norm_lang)
            except TypeError:
                return module.create_generator()
        for attr_name in dir(module):
            obj = getattr(module, attr_name)
            if isinstance(obj, type) and attr_name.endswith("Generator"):
                try:
                    return obj(lang=norm_lang)
                except TypeError:
                    return obj()

    if last_err is not None:
        raise ImportError(msg(norm_lang, "gen_not_found", pkg=clean_pkg, err=last_err)) from last_err
    raise ImportError(msg(norm_lang, "gen_no_class", pkg=clean_pkg))


class SCLTTranspiler:
    def __init__(
        self,
        extension_dir: Optional[Path] = None,
        generator: Optional[Any] = None,
        gen_module: str = "genCpp",
        lang: str = "eng",
    ) -> None:
        self.lang: str = normalize_lang(lang)
        self.extension_dir: Path = extension_dir if extension_dir else (PROGRAM_DIR / "extension")
        self.gen_module: str = gen_module
        self.generator: Any = (
            generator if generator is not None else load_generator(gen_module, lang=self.lang)
        )
        self.abstract_templates: Dict[str, AbstractTemplate] = {}
        self.triggers: Dict[str, TriggerDef] = {}
        self.known_trigger_names: Set[str] = set()
        self.trigger_handlers: List[TriggerHandler] = []
        self.user_funcs: Dict[str, UserFuncDef] = {}
        self.ai_tasks_count: int = 0
        self.declared_vars: Dict[str, str] = {}
        self.global_literals: Dict[str, str] = {}
        self.const_vars: Set[str] = set()
        self.stack_arrays: Set[str] = set()
        self.top_level_consts: List[str] = []
        self.top_level_globals: List[str] = []
        self.imported_modules: Set[str] = set()
        self.extension_blocks: List[str] = []
        self.mem_tracker: MemoryTracker = MemoryTracker(lang=self.lang)
        self._has_return_in_scope: bool = False
        self._in_trigger_def: bool = False
        self._loop_depth: int = 0

    def _prescan_triggers(self, lines: List[str]) -> None:
        """Предварительно регистрирует все объявления trigger, чтобы обработчики работали в любом месте файла."""
        for line in lines:
            code_part, _ = split_inline_comment(line)
            stripped = code_part.strip()
            m = re.match(r"^trigger\s+([A-Za-z_][A-Za-z0-9_-]*)\s*\(([^)]*)\)\s*:$", stripped)
            if m:
                self.known_trigger_names.add(m.group(1))

    def _resolve_module_files(self, target: str) -> Tuple[str, Path, Path, Path]:
        base_name = target[:-4] if target.endswith(".cpp") else target
        cpp_ext_path = self.extension_dir / f"{base_name}.cpp"
        hpp_path = self.extension_dir / f"{base_name}.hpp"
        h_path = self.extension_dir / f"{base_name}.h"
        return base_name, cpp_ext_path, hpp_path, h_path

    def parse_import(self, line: str, line_num: int) -> None:
        m = re.match(r"^import\s+(.+?)\s*;?$", line)
        if not m:
            raise SyntaxError(msg(self.lang, "bad_import", line=line_num, text=line))

        target = m.group(1).strip().strip('"').strip("'")
        if not target:
            raise SyntaxError(msg(self.lang, "bad_import", line=line_num, text=line))

        self.generator.add_import_marker(target)
        if target in self.imported_modules:
            return
        self.imported_modules.add(target)

        base_name, cpp_ext_path, hpp_path, h_path = self._resolve_module_files(target)

        if cpp_ext_path.exists():
            ext_src = cpp_ext_path.read_text(encoding="utf-8")
            sub = SCLTTranspiler(
                extension_dir=self.extension_dir,
                generator=load_generator(self.gen_module, lang=self.lang),
                gen_module=self.gen_module,
                lang=self.lang,
            )
            sub.imported_modules = self.imported_modules
            sub_lines = ext_src.splitlines()
            sub._prescan_triggers(sub_lines)
            sub_body, _ = sub.parse_statements(sub_lines, 0, 0, "")
            sub.mem_tracker.verify_all_freed(msg(self.lang, "scope_module", name=cpp_ext_path.name))

            self.generator.merge_from(sub.generator)
            for k, tpl in sub.abstract_templates.items():
                tpl.imported = True
                self.abstract_templates[k] = tpl
            for k, trig in sub.triggers.items():
                trig.imported = True
                self.triggers[k] = trig
                self.known_trigger_names.add(k)
            for k, ufunc in sub.user_funcs.items():
                ufunc.imported = True
                self.user_funcs[k] = ufunc
            self.const_vars.update(sub.const_vars)
            self.declared_vars.update(sub.declared_vars)
            self.global_literals.update(sub.global_literals)
            self.top_level_consts.extend(sub.top_level_consts)
            self.top_level_globals.extend(sub.top_level_globals)
            self.ai_tasks_count += sub.ai_tasks_count
            if sub_body:
                self.extension_blocks.extend(sub_body)
                self.extension_blocks.append("")
        elif hpp_path.exists():
            self.generator.add_custom_include(hpp_path.as_posix(), system=False)
        elif h_path.exists():
            self.generator.add_custom_include(h_path.as_posix(), system=False)
        else:
            clean_mod = sanitize_ident(base_name)
            self.generator.add_custom_include(clean_mod, system=True)

    def parse_from_import(self, line: str, line_num: int) -> None:
        m = re.match(r"^from\s+([A-Za-z0-9_./\"'-]+)\s+import\s+(.+?)\s*;?$", line)
        if not m:
            raise SyntaxError(msg(self.lang, "bad_from_import", line=line_num, text=line))

        target = m.group(1).strip().strip('"').strip("'")
        raw_items = [p.strip() for p in m.group(2).split(",") if p.strip()]
        if not target or not raw_items:
            raise SyntaxError(msg(self.lang, "bad_from_import", line=line_num, text=line))

        self.generator.add_from_import_marker(target, raw_items)
        base_name, cpp_ext_path, hpp_path, h_path = self._resolve_module_files(target)

        if cpp_ext_path.exists():
            ext_src = cpp_ext_path.read_text(encoding="utf-8")
            sub = SCLTTranspiler(
                extension_dir=self.extension_dir,
                generator=load_generator(self.gen_module, lang=self.lang),
                gen_module=self.gen_module,
                lang=self.lang,
            )
            sub.imported_modules = set(self.imported_modules)
            sub_lines = ext_src.splitlines()
            sub._prescan_triggers(sub_lines)
            sub.parse_statements(sub_lines, 0, 0, "")
            sub.mem_tracker.verify_all_freed(msg(self.lang, "scope_module", name=cpp_ext_path.name))

            self.generator.merge_from(sub.generator)
            for sym in raw_items:
                clean_sym = sanitize_ident(sym)
                if sym in sub.abstract_templates or clean_sym in sub.abstract_templates:
                    key = sym if sym in sub.abstract_templates else clean_sym
                    tpl = sub.abstract_templates[key]
                    tpl.imported = True
                    self.abstract_templates[key] = tpl
                elif sym in sub.triggers or clean_sym in sub.triggers:
                    key = sym if sym in sub.triggers else clean_sym
                    trig = sub.triggers[key]
                    trig.imported = True
                    self.triggers[key] = trig
                    self.known_trigger_names.add(key)
                elif sym in sub.user_funcs or clean_sym in sub.user_funcs:
                    key = sym if sym in sub.user_funcs else clean_sym
                    ufunc = sub.user_funcs[key]
                    ufunc.imported = True
                    self.user_funcs[key] = ufunc
                elif clean_sym in sub.const_vars or clean_sym in sub.declared_vars:
                    if clean_sym in sub.const_vars:
                        self.const_vars.add(clean_sym)
                    if clean_sym in sub.declared_vars:
                        self.declared_vars[clean_sym] = sub.declared_vars[clean_sym]
                    if clean_sym in sub.global_literals:
                        self.global_literals[clean_sym] = sub.global_literals[clean_sym]
                    for c_line in sub.top_level_consts:
                        if re.search(rf"\b{re.escape(clean_sym)}\b", c_line) and c_line not in self.top_level_consts:
                            self.top_level_consts.append(c_line)
                    for g_line in sub.top_level_globals:
                        if re.search(rf"\b{re.escape(clean_sym)}\b", g_line) and g_line not in self.top_level_globals:
                            self.top_level_globals.append(g_line)
                else:
                    raise SyntaxError(
                        msg(self.lang, "from_symbol_not_found", line=line_num, symbol=sym, module=target)
                    )
        elif hpp_path.exists():
            self.generator.add_custom_include(hpp_path.as_posix(), system=False)
        elif h_path.exists():
            self.generator.add_custom_include(h_path.as_posix(), system=False)
        else:
            clean_mod = sanitize_ident(base_name)
            self.generator.add_custom_include(clean_mod, system=True)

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

    def _get_indent(self, line: str) -> int:
        expanded = line.replace("\t", "    ")
        return len(expanded) - len(expanded.lstrip(" "))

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

    def transpile(self, source: str) -> str:
        self.generator = load_generator(self.gen_module, lang=self.lang)
        self.abstract_templates = {}
        self.triggers = {}
        self.known_trigger_names = set()
        self.trigger_handlers = []
        self.user_funcs = {}
        self.ai_tasks_count = 0
        self.declared_vars = {}
        self.global_literals = {}
        self.const_vars = set()
        self.stack_arrays = set()
        self.top_level_consts = []
        self.top_level_globals = []
        self.imported_modules = set()
        self.extension_blocks = []
        self.mem_tracker = MemoryTracker(lang=self.lang)
        self._has_return_in_scope = False
        self._in_trigger_def = False
        self._loop_depth = 0

        raw_lines = source.splitlines()
        self._prescan_triggers(raw_lines)
        main_body, _ = self.parse_statements(raw_lines, 0, 0, "    ")
        self.mem_tracker.verify_all_freed(msg(self.lang, "scope_main"))

        trigger_exec_lines: List[str] = []
        for handler in self.trigger_handlers:
            for comment in handler.leading_comments:
                trigger_exec_lines.append(f"    {comment}")
            cond_expr = f"({handler.trigger_ident_name}({', '.join(handler.args_formatted)}))"
            open_line = self.generator.emit_if_open("    ", cond_expr)
            trigger_exec_lines.append(append_comment(open_line, handler.header_comment))
            trigger_exec_lines.extend(handler.body_lines)
            trigger_exec_lines.append(self.generator.emit_block_close("    "))

        combined_main = trigger_exec_lines + main_body
        combined_globals = self.top_level_consts + self.top_level_globals

        all_funcs: Dict[str, UserFuncDef] = dict(self.user_funcs)
        for t_raw, t_def in self.triggers.items():
            all_funcs[f"__trigger_{t_raw}"] = UserFuncDef(
                raw_name=t_def.raw_name,
                ident_name=t_def.ident_name,
                params=t_def.params,
                has_return=True,
                body=t_def.body_lines + ["    return false;"],
                leading_comments=t_def.leading_comments,
                header_comment=t_def.header_comment,
                imported=t_def.imported,
            )

        try:
            return self.generator.assemble(
                extension_blocks=self.extension_blocks,
                user_funcs=all_funcs,
                abstracts=self.abstract_templates,
                main_body=combined_main,
                const_lines=combined_globals,
            )
        except TypeError:
            return self.generator.assemble(
                extension_blocks=self.extension_blocks,
                user_funcs=all_funcs,
                abstracts=self.abstract_templates,
                main_body=combined_main,
            )


def main() -> None:
    lang = normalize_lang(sys.argv[4] if len(sys.argv) > 4 else "eng")
    if len(sys.argv) < 2:
        print(msg(lang, "cli_usage"))
        sys.exit(1)

    in_path = sys.argv[1]
    out_path = sys.argv[2] if len(sys.argv) > 2 else in_path
    gen_module = sys.argv[3] if len(sys.argv) > 3 else "genCpp"

    with open(in_path, "r", encoding="utf-8") as f:
        src = f.read()

    transpiler = SCLTTranspiler(gen_module=gen_module, lang=lang)
    output_code = transpiler.transpile(src)

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(output_code + "\n")
    print(msg(lang, "cli_done", out_path=out_path))


if __name__ == "__main__":
    main()