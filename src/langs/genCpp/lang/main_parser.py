from __future__ import annotations

import importlib
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set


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
        AbstractTemplate,
        MemoryTracker,
        TriggerDef,
        TriggerHandler,
        UserFuncDef,
        append_comment,
        msg,
        normalize_lang,
    )
    from langs.genCpp.lang.parser.blocks import BlocksMixin
    from langs.genCpp.lang.parser.expr import ExprMixin
    from langs.genCpp.lang.parser.importer import ImporterMixin
    from langs.genCpp.lang.parser.statements import StatementsMixin
except ImportError:
    from validator import (  # type: ignore
        AbstractTemplate,
        MemoryTracker,
        TriggerDef,
        TriggerHandler,
        UserFuncDef,
        append_comment,
        msg,
        normalize_lang,
    )
    from parser.blocks import BlocksMixin  # type: ignore
    from parser.expr import ExprMixin  # type: ignore
    from parser.importer import ImporterMixin  # type: ignore
    from parser.statements import StatementsMixin  # type: ignore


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


class SCLTTranspiler(ImporterMixin, ExprMixin, BlocksMixin, StatementsMixin):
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
