from __future__ import annotations

import re
from pathlib import Path
from typing import Tuple

try:
    from langs.genCpp.lang.validator import (
        MemoryTracker,
        msg,
        sanitize_ident,
    )
except ImportError:
    from validator import (  # type: ignore
        MemoryTracker,
        msg,
        sanitize_ident,
    )


class ImporterMixin:
    """Миксин для обработки директив import и from ... import ..."""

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
            sub = self._create_subtranspiler()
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
            sub = self._create_subtranspiler()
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