from __future__ import annotations

import copy
import importlib
import re
import sys
from dataclasses import dataclass, field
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
    from langs.genCpp.log import MESSAGES, msg, normalize_lang
except ImportError:
    MESSAGES: Dict[str, Dict[str, str]] = {}

    def normalize_lang(lang: Optional[str]) -> str:
        if not lang:
            return "eng"
        val = lang.strip().lower()
        return "ru" if val in ("ru", "rus", "russian") else "eng"

    def msg(lang: str, key: str, **kwargs: Any) -> str:
        return key.format(**kwargs) if kwargs else key


KEYWORDS_AND_BUILTINS = {
    "def",
    "return",
    "if",
    "elif",
    "else",
    "while",
    "for",
    "in",
    "range",
    "break",
    "continue",
    "and",
    "or",
    "not",
    "true",
    "false",
    "import",
    "from",
    "create",
    "afunc",
    "aclass",
    "call",
    "spec",
    "alloc",
    "free",
    "stack",
    "const",
    "take",
    "print",
    "input",
    "Vec2",
    "Vec3",
    "file",
    "read_file",
    "read_lines",
    "write_file",
    "append_file",
    "file_exists",
    "find_files",
    "contains",
    "read_line",
    "write",
}


@dataclass
class ParamDef:
    name: str
    take: bool = False


@dataclass
class ArgStep:
    key: str
    description: str
    var_name: str
    comment: str = ""


@dataclass
class AbstractDef:
    kind: str  # "AF" or "AC"
    raw_name: str
    ident_name: str
    params: List[ParamDef]
    steps: List[ArgStep] = field(default_factory=list)
    body: List[str] = field(default_factory=list)
    leading_comments: List[str] = field(default_factory=list)
    header_comment: str = ""
    freed_line: Optional[int] = None
    imported: bool = False


@dataclass
class UserFuncDef:
    raw_name: str
    ident_name: str
    params: List[ParamDef]
    has_return: bool
    body: List[str]
    leading_comments: List[str] = field(default_factory=list)
    header_comment: str = ""
    imported: bool = False


@dataclass
class MemRecord:
    status: str  # "ALIVE", "FREED", "MOVED"
    is_array: bool
    line: int
    elem_type: str
    moved_to: str = ""


class MemoryTracker:
    def __init__(self, lang: str = "eng") -> None:
        self.lang: str = normalize_lang(lang)
        self.vars: Dict[str, MemRecord] = {}

    def clone(self) -> "MemoryTracker":
        new_tracker = MemoryTracker(lang=self.lang)
        new_tracker.vars = copy.deepcopy(self.vars)
        return new_tracker

    def alloc(self, name: str, is_array: bool, elem_type: str, line: int) -> None:
        if name in self.vars and self.vars[name].status == "ALIVE":
            raise SyntaxError(msg(self.lang, "alloc_exists", line=line, name=name))
        self.vars[name] = MemRecord(
            status="ALIVE",
            is_array=is_array,
            line=line,
            elem_type=elem_type,
        )

    def check_readable(self, name: str, line: int) -> None:
        if name not in self.vars:
            return
        rec = self.vars[name]
        if rec.status == "FREED":
            raise SyntaxError(msg(self.lang, "uaf", line=line, name=name))
        if rec.status == "MOVED":
            raise SyntaxError(msg(self.lang, "uam", line=line, name=name, moved_to=rec.moved_to))

    def move_to(self, name: str, target_fn: str, line: int) -> None:
        if name not in self.vars:
            raise SyntaxError(msg(self.lang, "move_unalloc", line=line, name=name, target_fn=target_fn))
        rec = self.vars[name]
        if rec.status == "FREED":
            raise SyntaxError(msg(self.lang, "move_freed", line=line, name=name, target_fn=target_fn))
        if rec.status == "MOVED":
            raise SyntaxError(
                msg(self.lang, "move_again", line=line, name=name, target_fn=target_fn, moved_to=rec.moved_to)
            )
        rec.status = "MOVED"
        rec.moved_to = target_fn

    def free(self, name: str, line: int) -> Tuple[bool, str]:
        if name not in self.vars:
            raise SyntaxError(msg(self.lang, "free_unalloc", line=line, name=name))
        rec = self.vars[name]
        if rec.status == "FREED":
            raise SyntaxError(msg(self.lang, "double_free", line=line, name=name))
        if rec.status == "MOVED":
            raise SyntaxError(msg(self.lang, "free_moved", line=line, name=name, moved_to=rec.moved_to))
        rec.status = "FREED"
        return rec.is_array, rec.elem_type

    def verify_all_freed(self, scope_label: str) -> None:
        leaks = [
            msg(self.lang, "leak_item", k=k, line=v.line)
            for k, v in self.vars.items()
            if v.status == "ALIVE"
        ]
        if leaks:
            raise SyntaxError(
                msg(self.lang, "leak_end", scope_label=scope_label, leaks=", ".join(leaks))
            )

    @staticmethod
    def verify_loop_invariance(
        before: "MemoryTracker", after: "MemoryTracker", line: int
    ) -> "MemoryTracker":
        lang = before.lang
        for key, rec_after in after.vars.items():
            if key not in before.vars:
                if rec_after.status == "ALIVE":
                    raise SyntaxError(msg(lang, "loop_leak", line=line, key=key))
            else:
                rec_before = before.vars[key]
                if rec_before.status != rec_after.status:
                    raise SyntaxError(
                        msg(
                            lang,
                            "loop_state",
                            line=line,
                            key=key,
                            before=rec_before.status,
                            after=rec_after.status,
                        )
                    )
        return before.clone()

    @staticmethod
    def merge_branches(
        branch_a: "MemoryTracker", branch_b: "MemoryTracker", line: int
    ) -> "MemoryTracker":
        lang = branch_a.lang
        all_keys = set(branch_a.vars.keys()) | set(branch_b.vars.keys())
        merged = MemoryTracker(lang=lang)

        for key in all_keys:
            in_a = key in branch_a.vars
            in_b = key in branch_b.vars

            if in_a != in_b:
                raise SyntaxError(msg(lang, "branch_missing", line=line, key=key))

            rec_a = branch_a.vars[key]
            rec_b = branch_b.vars[key]

            if rec_a.status != rec_b.status:
                raise SyntaxError(
                    msg(
                        lang,
                        "branch_state",
                        line=line,
                        key=key,
                        if_st=rec_a.status,
                        else_st=rec_b.status,
                    )
                )

            merged.vars[key] = copy.deepcopy(rec_a)

        return merged


def sanitize_ident(name: str) -> str:
    return name.strip().replace("-", "_")


def split_inline_comment(line: str) -> Tuple[str, str]:
    in_str = False
    str_char = ""
    i = 0
    while i < len(line):
        ch = line[i]
        if in_str:
            if ch == "\\" and i + 1 < len(line):
                i += 2
                continue
            if ch == str_char:
                in_str = False
        else:
            if ch in ('"', "'"):
                in_str = True
                str_char = ch
            elif ch == "/" and i + 1 < len(line) and line[i + 1] == "/":
                return line[:i].rstrip(), line[i:].rstrip()
            elif ch == "#":
                rest = line[i + 1 :].lstrip()
                return line[:i].rstrip(), f"// {rest}" if rest else "//"
        i += 1
    return line, ""


def append_comment(code_line: str, comment: str) -> str:
    if not comment:
        return code_line
    return f"{code_line} {comment}"


def replace_logical_operators(expr: str) -> str:
    out: List[str] = []
    i = 0
    n = len(expr)
    while i < n:
        ch = expr[i]
        if ch in ('"', "'"):
            quote = ch
            start = i
            i += 1
            while i < n:
                if expr[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if expr[i] == quote:
                    i += 1
                    break
                i += 1
            out.append(expr[start:i])
            continue

        if ch.isalpha() or ch == "_":
            start = i
            while i < n and (expr[i].isalnum() or expr[i] in ("_", "-")):
                i += 1
            word = expr[start:i]
            if word == "and":
                out.append("&&")
            elif word == "or":
                out.append("||")
            elif word == "not":
                out.append("!")
            else:
                out.append(sanitize_ident(word))
            continue

        out.append(ch)
        i += 1
    return "".join(out)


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
        self.abstracts: Dict[str, AbstractDef] = {}
        self.user_funcs: Dict[str, UserFuncDef] = {}
        self.ai_tasks_count: int = 0
        self.declared_vars: Dict[str, str] = {}
        self.const_vars: Set[str] = set()
        self.stack_arrays: Set[str] = set()
        self.top_level_consts: List[str] = []
        self.imported_modules: Set[str] = set()
        self.extension_blocks: List[str] = []
        self.mem_tracker: MemoryTracker = MemoryTracker(lang=self.lang)
        self._has_return_in_scope: bool = False
        self._loop_depth: int = 0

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
            sub_body, _ = sub.parse_statements(sub_lines, 0, 0, "", in_call_ac=False)
            sub.mem_tracker.verify_all_freed(msg(self.lang, "scope_module", name=cpp_ext_path.name))

            self.generator.merge_from(sub.generator)
            for k, adef in sub.abstracts.items():
                adef.imported = True
                self.abstracts[k] = adef
            for k, ufunc in sub.user_funcs.items():
                ufunc.imported = True
                self.user_funcs[k] = ufunc
            self.const_vars.update(sub.const_vars)
            self.declared_vars.update(sub.declared_vars)
            self.top_level_consts.extend(sub.top_level_consts)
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
            sub.parse_statements(sub_lines, 0, 0, "", in_call_ac=False)
            sub.mem_tracker.verify_all_freed(msg(self.lang, "scope_module", name=cpp_ext_path.name))

            self.generator.merge_from(sub.generator)
            for sym in raw_items:
                clean_sym = sanitize_ident(sym)
                if sym in sub.abstracts:
                    adef = sub.abstracts[sym]
                    adef.imported = True
                    self.abstracts[sym] = adef
                    if adef.kind == "AC":
                        self.ai_tasks_count += len(adef.steps)
                elif clean_sym in sub.abstracts:
                    adef = sub.abstracts[clean_sym]
                    adef.imported = True
                    self.abstracts[clean_sym] = adef
                    if adef.kind == "AC":
                        self.ai_tasks_count += len(adef.steps)
                elif sym in sub.user_funcs:
                    ufunc = sub.user_funcs[sym]
                    ufunc.imported = True
                    self.user_funcs[sym] = ufunc
                elif clean_sym in sub.user_funcs:
                    ufunc = sub.user_funcs[clean_sym]
                    ufunc.imported = True
                    self.user_funcs[clean_sym] = ufunc
                elif clean_sym in sub.const_vars:
                    self.const_vars.add(clean_sym)
                    if clean_sym in sub.declared_vars:
                        self.declared_vars[clean_sym] = sub.declared_vars[clean_sym]
                    for c_line in sub.top_level_consts:
                        if re.search(rf"\b{re.escape(clean_sym)}\b", c_line) and c_line not in self.top_level_consts:
                            self.top_level_consts.append(c_line)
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

    def _split_top_level_args(self, args_str: str) -> List[str]:
        parts: List[str] = []
        current: List[str] = []
        depth = 0
        in_str = False
        str_char = ""
        i = 0
        while i < len(args_str):
            ch = args_str[i]
            if in_str:
                current.append(ch)
                if ch == "\\" and i + 1 < len(args_str):
                    current.append(args_str[i + 1])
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
                elif ch == "," and depth == 0:
                    parts.append("".join(current).strip())
                    current = []
                else:
                    current.append(ch)
            i += 1
        if current:
            val = "".join(current).strip()
            if val:
                parts.append(val)
        return parts

    def _parse_param_list(self, params_raw: str, line_num: int) -> List[ParamDef]:
        params: List[ParamDef] = []
        for raw_p in params_raw.split(","):
            p = raw_p.strip()
            if not p:
                continue
            take_m = re.match(r"^take\s+([A-Za-z_][A-Za-z0-9_-]*)$", p)
            if take_m:
                params.append(ParamDef(name=sanitize_ident(take_m.group(1)), take=True))
            elif re.match(r"^[A-Za-z_][A-Za-z0-9_-]*$", p):
                params.append(ParamDef(name=sanitize_ident(p), take=False))
            else:
                raise SyntaxError(msg(self.lang, "bad_param", p=p, line=line_num))
        return params

    def parse_def_block(
        self,
        lines: List[str],
        start_idx: int,
        leading_comments: Optional[List[str]] = None,
    ) -> int:
        header_code, header_comment = split_inline_comment(lines[start_idx])
        header = header_code.strip()
        line_num = start_idx + 1
        m = re.match(r"^def\s+([A-Za-z_][A-Za-z0-9_-]*)\s*\(([^)]*)\)\s*:$", header)
        if not m:
            raise SyntaxError(msg(self.lang, "bad_def", line=line_num, header=header))

        raw_name = m.group(1)
        ident_name = sanitize_ident(raw_name)
        params = self._parse_param_list(m.group(2), line_num)
        base_indent = self._get_indent(lines[start_idx])

        saved_vars = self.declared_vars.copy()
        saved_consts = self.const_vars.copy()
        saved_stacks = self.stack_arrays.copy()
        saved_tracker = self.mem_tracker
        saved_has_return = self._has_return_in_scope
        saved_loop_depth = self._loop_depth

        self.declared_vars = {c: saved_vars[c] for c in saved_consts if c in saved_vars}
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
            in_call_ac=False,
            allow_arg_step=False,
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

    def parse_abstract_block(
        self,
        lines: List[str],
        start_idx: int,
        leading_comments: Optional[List[str]] = None,
    ) -> int:
        header_code, header_comment = split_inline_comment(lines[start_idx])
        header = header_code.strip()
        line_num = start_idx + 1

        m = re.match(
            r"^(?:create\s+(afunc|aclass)|CREATE\s+(AF|AC))\s+([A-Za-z0-9_-]+)\s*\(([^)]*)\)\s*:$",
            header,
        )
        if not m:
            raise SyntaxError(msg(self.lang, "bad_create", line=line_num, header=header))

        raw_kind = m.group(1) or m.group(2)
        kind = "AF" if raw_kind in ("afunc", "AF") else "AC"
        raw_name = m.group(3)
        ident_name = sanitize_ident(raw_name)
        params = self._parse_param_list(m.group(4), line_num)
        base_indent = self._get_indent(lines[start_idx])

        if kind == "AC":
            steps: List[ArgStep] = []
            idx = start_idx + 1
            while idx < len(lines):
                raw = lines[idx]
                raw_no_comment, step_comment = split_inline_comment(raw)
                stripped = raw_no_comment.strip()
                if not stripped:
                    idx += 1
                    continue
                if self._get_indent(raw) > base_indent:
                    step_m = re.match(
                        r'^"([^"]+)"\s*=\s*(?:spec|arg)\(\s*"([^"]*)"(?:\s*,\s*([A-Za-z0-9_-]+))?\s*\)\s*;?$',
                        stripped,
                    )
                    if not step_m:
                        raise SyntaxError(msg(self.lang, "ac_only_spec", line=idx + 1))
                    raw_var = step_m.group(3)
                    steps.append(
                        ArgStep(
                            key=step_m.group(1),
                            description=step_m.group(2),
                            var_name=sanitize_ident(raw_var) if raw_var else "",
                            comment=step_comment,
                        )
                    )
                    idx += 1
                else:
                    break

            self.abstracts[raw_name] = AbstractDef(
                kind=kind,
                raw_name=raw_name,
                ident_name=ident_name,
                params=params,
                steps=steps,
                leading_comments=list(leading_comments) if leading_comments else [],
                header_comment=header_comment,
            )
            return idx

        saved_vars = self.declared_vars.copy()
        saved_consts = self.const_vars.copy()
        saved_stacks = self.stack_arrays.copy()
        saved_tracker = self.mem_tracker
        saved_has_return = self._has_return_in_scope
        saved_loop_depth = self._loop_depth

        self.declared_vars = {c: saved_vars[c] for c in saved_consts if c in saved_vars}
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
            in_call_ac=False,
            allow_arg_step=True,
            allow_return=False,
        )
        self.mem_tracker.verify_all_freed(msg(self.lang, "scope_af", name=raw_name))

        self.declared_vars = saved_vars
        self.const_vars = saved_consts
        self.stack_arrays = saved_stacks
        self.mem_tracker = saved_tracker
        self._has_return_in_scope = saved_has_return
        self._loop_depth = saved_loop_depth

        self.abstracts[raw_name] = AbstractDef(
            kind=kind,
            raw_name=raw_name,
            ident_name=ident_name,
            params=params,
            body=body_lines,
            leading_comments=list(leading_comments) if leading_comments else [],
            header_comment=header_comment,
        )
        return next_idx

    def _get_abstract(self, raw_name: str, expected_kind: str, line_num: int) -> AbstractDef:
        adef = self.abstracts.get(raw_name)
        if adef is None:
            raise SyntaxError(msg(self.lang, "abstract_not_found", line=line_num, name=raw_name))
        if adef.kind != expected_kind:
            actual_lbl = "afunc" if adef.kind == "AF" else "aclass"
            expected_lbl = "afunc" if expected_kind == "AF" else "aclass"
            raise SyntaxError(
                msg(
                    self.lang,
                    "abstract_kind_mismatch",
                    line=line_num,
                    name=raw_name,
                    actual_kind=actual_lbl,
                    expected_kind=expected_lbl,
                )
            )
        if adef.freed_line is not None:
            kind_lbl = "afunc" if adef.kind == "AF" else "aclass"
            raise SyntaxError(
                msg(
                    self.lang,
                    "abstract_freed",
                    line=line_num,
                    name=raw_name,
                    kind=kind_lbl,
                    freed_line=adef.freed_line,
                )
            )
        return adef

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

        vec2_m = re.match(r"^Vec2\s*[\{\(](.*)[\}\)]$", expr)
        if vec2_m:
            args_list = self._split_top_level_args(vec2_m.group(1))
            if len(args_list) != 2:
                raise SyntaxError(msg(self.lang, "vec2_args", line=line_num, count=len(args_list)))
            formatted_args = [self.format_expr(a, line_num)[0] for a in args_list]
            return self.generator.format_vec2(formatted_args)

        vec3_m = re.match(r"^Vec3\s*[\{\(](.*)[\}\)]$", expr)
        if vec3_m:
            args_list = self._split_top_level_args(vec3_m.group(1))
            if len(args_list) not in (2, 3):
                raise SyntaxError(msg(self.lang, "vec3_args", line=line_num, count=len(args_list)))
            formatted_args = [self.format_expr(a, line_num)[0] for a in args_list]
            return self.generator.format_vec3(formatted_args)

        if expr.startswith("[") and expr.endswith("]"):
            inner = expr[1:-1].strip()
            if not inner:
                raise SyntaxError(msg(self.lang, "empty_list_literal", line=line_num))
            raw_items = self._split_top_level_args(inner)
            formatted_items: List[str] = []
            inferred_elems: List[str] = []
            for it in raw_items:
                c_code, c_type = self.format_expr(it, line_num)
                formatted_items.append(c_code)
                inferred_elems.append(c_type)
            elem_type = self._unify_element_types(inferred_elems)
            return self.generator.format_list(formatted_items, elem_type)

        func_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*\((.*)\)$", expr)
        if func_m:
            raw_fn = func_m.group(1)
            args_str = func_m.group(2).strip()
            args_list = self._split_top_level_args(args_str) if args_str else []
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

    def _unify_element_types(self, types: List[str]) -> str:
        clean = [t for t in types if t and t != "auto"]
        if not clean:
            return "auto"
        unique = set(clean)
        if len(unique) == 1:
            return next(iter(unique))
        if unique <= {"int", "double"}:
            return "double"
        return "auto"

    def format_condition(self, cond: str, line_num: int) -> Tuple[str, List[str]]:
        cond = cond.strip()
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
        if raw_name in self.abstracts:
            params = self.abstracts[raw_name].params
        elif raw_name in self.user_funcs:
            params = self.user_funcs[raw_name].params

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
        in_call_ac: bool,
        allow_arg_step: bool,
        allow_return: bool,
    ) -> Tuple[List[str], int]:
        return self.parse_statements(
            lines,
            open_idx + 1,
            cur_indent + 1,
            target_indent + "    ",
            in_call_ac=in_call_ac,
            allow_arg_step=allow_arg_step,
            allow_return=allow_return,
        )

    def parse_statements(
        self,
        lines: List[str],
        start_idx: int,
        base_indent: int,
        target_indent: str,
        in_call_ac: bool = False,
        allow_arg_step: bool = False,
        allow_return: bool = False,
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

            if stripped.startswith("def "):
                if base_indent > 0:
                    raise SyntaxError(msg(self.lang, "nested_def", line=line_num))
                block_comments = pending_comments
                pending_comments = []
                idx = self.parse_def_block(lines, idx, leading_comments=block_comments)
                continue

            if stripped.startswith(("create afunc ", "create aclass ", "CREATE AF ", "CREATE AC ")):
                if base_indent > 0:
                    raise SyntaxError(msg(self.lang, "nested_create", line=line_num))
                block_comments = pending_comments
                pending_comments = []
                idx = self.parse_abstract_block(lines, idx, leading_comments=block_comments)
                continue

            if pending_comments:
                out.extend(f"{target_indent}{c}" for c in pending_comments)
                pending_comments.clear()

            if allow_arg_step:
                step_m = re.match(
                    r'^"([^"]+)"\s*=\s*(?:spec|arg)\(\s*"([^"]*)"(?:\s*,\s*([A-Za-z0-9_-]+))?\s*\)\s*;?$',
                    stripped,
                )
                if step_m:
                    self.ai_tasks_count += 1
                    raw_var = step_m.group(3)
                    emitted = self.generator.emit_ai_step(
                        target_indent,
                        step_m.group(1),
                        step_m.group(2),
                        sanitize_ident(raw_var) if raw_var else "",
                    )
                    out.append(append_comment(emitted, inline_comment))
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
                    raise SyntaxError(msg(self.lang, "return_only_def", line=line_num))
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

            const_m = re.match(r"^const\s+([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*(.+?)\s*;?$", stripped)
            if const_m:
                c_name = sanitize_ident(const_m.group(1))
                if c_name in self.const_vars or c_name in self.declared_vars:
                    raise SyntaxError(msg(self.lang, "const_reassign", line=line_num, name=c_name))
                rhs_code, inferred_t = self.format_expr(const_m.group(2), line_num)
                self.declared_vars[c_name] = inferred_t
                self.const_vars.add(c_name)
                emitted = self.generator.emit_const_decl(
                    "" if base_indent == 0 else target_indent, inferred_t, c_name, rhs_code
                )
                if base_indent == 0:
                    self.top_level_consts.append(append_comment(emitted, inline_comment))
                else:
                    out.append(append_comment(emitted, inline_comment))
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
                    raw_items = self._split_top_level_args(inner) if inner else []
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
                    elem_type = self._unify_element_types(elem_types)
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
                    args_list = self._split_top_level_args(args_str) if args_str else []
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
                    args_list = self._split_top_level_args(args_str) if args_str else []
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

            free_abs_m = re.match(
                r"^(?:free|FREE)\s+(?:(afunc|aclass|AF|AC)\s+)?([A-Za-z_][A-Za-z0-9_-]*)\s*;?$",
                stripped,
            )
            if free_abs_m:
                explicit_kind = free_abs_m.group(1)
                raw_target = free_abs_m.group(2)

                if explicit_kind is not None or raw_target in self.abstracts:
                    expected = (
                        ("AF" if explicit_kind in ("afunc", "AF") else "AC")
                        if explicit_kind
                        else self.abstracts[raw_target].kind
                    )
                    adef = self.abstracts.get(raw_target)
                    if adef is None:
                        raise SyntaxError(msg(self.lang, "abstract_not_found", line=line_num, name=raw_target))
                    if adef.kind != expected:
                        actual_lbl = "afunc" if adef.kind == "AF" else "aclass"
                        expected_lbl = "afunc" if expected == "AF" else "aclass"
                        raise SyntaxError(
                            msg(
                                self.lang,
                                "abstract_kind_mismatch",
                                line=line_num,
                                name=raw_target,
                                actual_kind=actual_lbl,
                                expected_kind=expected_lbl,
                            )
                        )
                    kind_lbl = "afunc" if adef.kind == "AF" else "aclass"
                    if adef.freed_line is not None:
                        raise SyntaxError(
                            msg(
                                self.lang,
                                "abstract_double_free",
                                line=line_num,
                                name=raw_target,
                                kind=kind_lbl,
                            )
                        )
                    adef.freed_line = line_num
                    emitted = self.generator.emit_free_abstract(target_indent, kind_lbl, raw_target)
                    out.append(append_comment(emitted, inline_comment))
                    idx += 1
                    continue

                var_name = sanitize_ident(raw_target)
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

            call_af_m = re.match(r"^(?:call\s+afunc|CALL\s+AF)\s+([A-Za-z0-9_-]+)\s*\((.*)\)\s*;?$", stripped)
            if call_af_m:
                raw_name = call_af_m.group(1)
                args_raw = call_af_m.group(2)
                adef = self._get_abstract(raw_name, "AF", line_num)
                args_list = self._split_top_level_args(args_raw)
                formatted_args = [self.format_expr(a, line_num)[0] for a in args_list]
                self._apply_call_ownership(raw_name, args_list, line_num)
                emitted = self.generator.emit_call_af(target_indent, adef.ident_name, formatted_args)
                out.append(append_comment(emitted, inline_comment))
                idx += 1
                continue

            call_ac_m = re.match(r"^(?:CALL\s+AC|call)\s+([A-Za-z0-9_-]+)\s*\((.*)\)\s*:$", stripped)
            if call_ac_m:
                raw_name = call_ac_m.group(1)
                args_raw = call_ac_m.group(2)
                adef = self._get_abstract(raw_name, "AC", line_num)
                args_list = self._split_top_level_args(args_raw)
                formatted_args = [self.format_expr(a, line_num)[0] for a in args_list]
                self._apply_call_ownership(raw_name, args_list, line_num)

                open_line = self.generator.emit_call_ac_open(target_indent, adef.ident_name, formatted_args)
                out.append(append_comment(open_line, inline_comment))
                body_lines, next_idx = self._parse_block_body(
                    lines,
                    idx,
                    cur_indent,
                    target_indent,
                    in_call_ac=True,
                    allow_arg_step=allow_arg_step,
                    allow_return=allow_return,
                )
                out.extend(body_lines)
                out.append(self.generator.emit_block_close(target_indent))
                idx = next_idx
                continue

            # Универсальный вызов: call fn(args); (поддерживает обычные def, afunc и внешние функции)
            call_stmt_m = re.match(r"^call\s+([A-Za-z_][A-Za-z0-9_-]*)\s*\((.*)\)\s*;?$", stripped)
            if call_stmt_m:
                raw_fn = call_stmt_m.group(1)
                args_raw = call_stmt_m.group(2).strip()
                args_list = self._split_top_level_args(args_raw) if args_raw else []
                if raw_fn in self.abstracts:
                    adef = self._get_abstract(raw_fn, "AF", line_num)
                    formatted_args = [self.format_expr(a, line_num)[0] for a in args_list]
                    self._apply_call_ownership(raw_fn, args_list, line_num)
                    emitted = self.generator.emit_call_af(target_indent, adef.ident_name, formatted_args)
                else:
                    expr_code, _ = self.format_expr(f"{raw_fn}({args_raw})", line_num)
                    emitted = self.generator.emit_standalone_call(target_indent, expr_code)
                out.append(append_comment(emitted, inline_comment))
                idx += 1
                continue

            print_m = re.match(r"^print\s*\((.*)\)\s*;?$", stripped)
            if print_m:
                args_raw = print_m.group(1).strip()
                if not args_raw:
                    emitted = self.generator.emit_print(target_indent, [])
                else:
                    args_list = self._split_top_level_args(args_raw)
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
                    args_list = self._split_top_level_args(args_raw)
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
                cond_code, undeclared = self.format_condition(while_m.group(1), line_num)
                if in_call_ac:
                    for flag in undeclared:
                        self.ai_tasks_count += 1
                        out.extend(self.generator.emit_context_flag(target_indent, flag))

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
                        in_call_ac=in_call_ac,
                        allow_arg_step=allow_arg_step,
                        allow_return=allow_return,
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
                range_args_raw = self._split_top_level_args(for_range_m.group(2))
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
                        in_call_ac=in_call_ac,
                        allow_arg_step=allow_arg_step,
                        allow_return=allow_return,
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
                        in_call_ac=in_call_ac,
                        allow_arg_step=allow_arg_step,
                        allow_return=allow_return,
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
                cond_code, undeclared = self.format_condition(if_m.group(1), line_num)
                if in_call_ac:
                    for flag in undeclared:
                        self.ai_tasks_count += 1
                        out.extend(self.generator.emit_context_flag(target_indent, flag))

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
                    in_call_ac=in_call_ac,
                    allow_arg_step=allow_arg_step,
                    allow_return=allow_return,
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
                        elif_cond, elif_undecl = self.format_condition(elif_m.group(1), elif_line_num)
                        if in_call_ac:
                            for flag in elif_undecl:
                                self.ai_tasks_count += 1
                                out.extend(self.generator.emit_context_flag(target_indent, flag))
                        elif_open = self.generator.emit_elif_open(target_indent, elif_cond)
                        out.append(append_comment(elif_open, next_comment))
                        elif_lines, after_elif_idx = self._parse_block_body(
                            lines,
                            idx,
                            cur_indent,
                            target_indent,
                            in_call_ac=in_call_ac,
                            allow_arg_step=allow_arg_step,
                            allow_return=allow_return,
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
                            in_call_ac=in_call_ac,
                            allow_arg_step=allow_arg_step,
                            allow_return=allow_return,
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

            assign_m = re.match(r"^([A-Za-z_][A-Za-z0-9_.\[\]-]*)\s*=\s*(.+?)\s*;?$", stripped)
            if assign_m:
                lhs_raw = assign_m.group(1)
                rhs_raw = assign_m.group(2)
                is_compound_lhs = "." in lhs_raw or "[" in lhs_raw
                root_ident = sanitize_ident(re.split(r"[.\[]", lhs_raw, maxsplit=1)[0])

                if root_ident in self.const_vars:
                    raise SyntaxError(msg(self.lang, "const_reassign", line=line_num, name=root_ident))

                rhs_code, inferred_type = self.format_expr(rhs_raw, line_num)

                if is_compound_lhs:
                    self.mem_tracker.check_readable(root_ident, line_num)
                    lhs_code, _ = self.format_expr(lhs_raw, line_num)
                    emitted = self.generator.emit_assign(target_indent, lhs_code, rhs_code)
                elif root_ident in self.declared_vars:
                    emitted = self.generator.emit_assign(target_indent, root_ident, rhs_code)
                else:
                    self.declared_vars[root_ident] = inferred_type
                    emitted = self.generator.emit_var_decl(target_indent, inferred_type, root_ident, rhs_code)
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
        self.abstracts = {}
        self.user_funcs = {}
        self.ai_tasks_count = 0
        self.declared_vars = {}
        self.const_vars = set()
        self.stack_arrays = set()
        self.top_level_consts = []
        self.imported_modules = set()
        self.extension_blocks = []
        self.mem_tracker = MemoryTracker(lang=self.lang)
        self._has_return_in_scope = False
        self._loop_depth = 0

        raw_lines = source.splitlines()
        main_body, _ = self.parse_statements(raw_lines, 0, 0, "    ", in_call_ac=False)
        self.mem_tracker.verify_all_freed(msg(self.lang, "scope_main"))

        added_tasks = self.generator.count_abstract_tasks(self.abstracts)
        self.ai_tasks_count += added_tasks

        try:
            return self.generator.assemble(
                extension_blocks=self.extension_blocks,
                user_funcs=self.user_funcs,
                abstracts=self.abstracts,
                main_body=main_body,
                const_lines=self.top_level_consts,
            )
        except TypeError:
            return self.generator.assemble(
                extension_blocks=self.extension_blocks,
                user_funcs=self.user_funcs,
                abstracts=self.abstracts,
                main_body=main_body,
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