from __future__ import annotations

import copy
import importlib
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

PROGRAM_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)

MESSAGES: Dict[str, Dict[str, str]] = {
    "ru": {
        "alloc_exists": "Строка {line}: Переменная '{name}' уже выделена (утечка памяти при перезаписи).",
        "uaf": "Строка {line}: Обращение к уже освобождённой памяти '{name}' (Use-After-Free).",
        "uam": "Строка {line}: Обращение к переменной '{name}', права на которую уже переданы в '{moved_to}' (Use-After-Move).",
        "move_unalloc": "Строка {line}: Передача владения '{name}' в '{target_fn}', но память под '{name}' не была выделена через ALLOC.",
        "move_freed": "Строка {line}: Попытка передать уже освобождённую память '{name}' в '{target_fn}'.",
        "move_again": "Строка {line}: Повторная передача владения '{name}' в '{target_fn}' (ранее передана в '{moved_to}').",
        "free_unalloc": "Строка {line}: Попытка освободить невыделенную переменную '{name}' (нет парного ALLOC).",
        "double_free": "Строка {line}: Повторное освобождение памяти '{name}' (Double-Free).",
        "free_moved": "Строка {line}: Нельзя вызвать FREE для '{name}' — права владения уже переданы в '{moved_to}'.",
        "leak_item": "'{k}' (выделена на строке {line})",
        "leak_end": "Утечка памяти в конце {scope_label}! Не освобождены переменные: {leaks}.",
        "loop_leak": "Строка {line}: Утечка памяти в цикле — переменная '{key}' выделяется на каждой итерации без FREE внутри цикла.",
        "loop_state": "Строка {line}: Небезопасное изменение состояния внешней памяти '{key}' внутри цикла ({before} -> {after} приведёт к Double-Free или Use-After-Free на следующей итерации).",
        "branch_missing": "Строка {line}: Расхождение памяти в ветках if/else — переменная '{key}' выделена только в одной из веток.",
        "branch_state": "Строка {line}: Расхождение состояний памяти в ветках if/else для '{key}' (в ветке if: {if_st}, в ветке else: {else_st}).",
        "gen_not_found": "Не найден генератор в пакете 'langs.{pkg}': {err}",
        "gen_no_class": "Пакет 'langs.{pkg}' не содержит генератор кода.",
        "bad_import": "Некорректный синтаксис import на строке {line}: {text}",
        "scope_module": "модуля '{name}'",
        "scope_func": "функции '{name}'",
        "scope_af": "AF '{name}'",
        "scope_main": "главного блока main()",
        "bad_param": "Некорректный параметр '{p}' на строке {line}",
        "bad_def": "Некорректный заголовок функции def на строке {line}: {header}",
        "bad_create": "Некорректный заголовок CREATE на строке {line}: {header}",
        "ac_only_arg": "Строка {line}: Внутри CREATE AC разрешены только шаги arg(...) (исполняемые команды допустимы только в CREATE AF).",
        "vec2_args": "Строка {line}: Vec2 требует ровно 2 аргумента (получено {count}).",
        "vec3_args": "Строка {line}: Vec3 требует 2 или 3 аргумента (получено {count}).",
        "return_only_def": "Строка {line}: Оператор 'return' допустим только внутри функции def.",
        "nested_def": "Строка {line}: Вложенные объявления def не поддерживаются.",
        "nested_create": "Строка {line}: Вложенные объявления CREATE не поддерживаются.",
        "bad_alloc": "Некорректный синтаксис ALLOC на строке {line}: ожидается Type(args) или Type[size]",
        "range_args": "Строка {line}: range() принимает от 1 до 3 аргументов (получено {count}).",
        "undeclared_aug": "Строка {line}: Переменная '{name}' не объявлена до операции '{op}'.",
        "unknown_stmt": "Неизвестная конструкция на строке {line}: {text}",
        "cli_usage": "Использование: python parser.py <input.cpp> [output.cpp] [gen_module] [lang]",
        "cli_done": "Сгенерировано: {out_path}",
    },
    "eng": {
        "alloc_exists": "Line {line}: Variable '{name}' is already allocated (memory leak on overwrite).",
        "uaf": "Line {line}: Access to already freed memory '{name}' (Use-After-Free).",
        "uam": "Line {line}: Access to variable '{name}' whose ownership was already moved to '{moved_to}' (Use-After-Move).",
        "move_unalloc": "Line {line}: Moving ownership of '{name}' to '{target_fn}', but '{name}' was not allocated via ALLOC.",
        "move_freed": "Line {line}: Attempt to move already freed memory '{name}' to '{target_fn}'.",
        "move_again": "Line {line}: Duplicate ownership move of '{name}' to '{target_fn}' (previously moved to '{moved_to}').",
        "free_unalloc": "Line {line}: Attempt to free unallocated variable '{name}' (no matching ALLOC).",
        "double_free": "Line {line}: Double free of memory '{name}' (Double-Free).",
        "free_moved": "Line {line}: Cannot call FREE on '{name}' — ownership was already moved to '{moved_to}'.",
        "leak_item": "'{k}' (allocated at line {line})",
        "leak_end": "Memory leak at the end of {scope_label}! Unfreed variables: {leaks}.",
        "loop_leak": "Line {line}: Memory leak in loop — variable '{key}' is allocated on every iteration without FREE inside the loop.",
        "loop_state": "Line {line}: Unsafe state change of outer memory '{key}' inside loop ({before} -> {after} will cause Double-Free or Use-After-Free on the next iteration).",
        "branch_missing": "Line {line}: Memory mismatch in if/else branches — variable '{key}' is allocated in only one branch.",
        "branch_state": "Line {line}: Memory state mismatch in if/else branches for '{key}' (if branch: {if_st}, else branch: {else_st}).",
        "gen_not_found": "Generator not found in package 'langs.{pkg}': {err}",
        "gen_no_class": "Package 'langs.{pkg}' does not contain a code generator.",
        "bad_import": "Invalid import syntax at line {line}: {text}",
        "scope_module": "module '{name}'",
        "scope_func": "function '{name}'",
        "scope_af": "AF '{name}'",
        "scope_main": "main() block",
        "bad_param": "Invalid parameter '{p}' at line {line}",
        "bad_def": "Invalid def function header at line {line}: {header}",
        "bad_create": "Invalid CREATE header at line {line}: {header}",
        "ac_only_arg": "Line {line}: Only arg(...) steps are allowed inside CREATE AC (executable statements are only allowed in CREATE AF).",
        "vec2_args": "Line {line}: Vec2 requires exactly 2 arguments (got {count}).",
        "vec3_args": "Line {line}: Vec3 requires 2 or 3 arguments (got {count}).",
        "return_only_def": "Line {line}: 'return' statement is only allowed inside a def function.",
        "nested_def": "Line {line}: Nested def declarations are not supported.",
        "nested_create": "Line {line}: Nested CREATE declarations are not supported.",
        "bad_alloc": "Invalid ALLOC syntax at line {line}: expected Type(args) or Type[size]",
        "range_args": "Line {line}: range() accepts 1 to 3 arguments (got {count}).",
        "undeclared_aug": "Line {line}: Variable '{name}' is not declared before '{op}' operation.",
        "unknown_stmt": "Unknown construct at line {line}: {text}",
        "cli_usage": "Usage: python parser.py <input.cpp> [output.cpp] [gen_module] [lang]",
        "cli_done": "Generated: {out_path}",
    },
}


def normalize_lang(lang: Optional[str]) -> str:
    if not lang:
        return "eng"
    val = lang.strip().lower()
    if val in ("ru", "rus", "russian"):
        return "ru"
    return "eng"


def msg(lang: str, key: str, **kwargs: Any) -> str:
    norm = normalize_lang(lang)
    table = MESSAGES.get(norm, MESSAGES["eng"])
    template = table.get(key, MESSAGES["eng"].get(key, key))
    return template.format(**kwargs)


@dataclass
class ParamDef:
    name: str
    take: bool = False


@dataclass
class ArgStep:
    key: str
    description: str
    var_name: str


@dataclass
class AbstractDef:
    kind: str
    raw_name: str
    ident_name: str
    params: List[ParamDef]
    steps: List[ArgStep] = field(default_factory=list)
    body: List[str] = field(default_factory=list)


@dataclass
class UserFuncDef:
    raw_name: str
    ident_name: str
    params: List[ParamDef]
    has_return: bool
    body: List[str]


@dataclass
class MemRecord:
    status: str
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

    def free(self, name: str, line: int) -> bool:
        if name not in self.vars:
            raise SyntaxError(msg(self.lang, "free_unalloc", line=line, name=name))
        rec = self.vars[name]
        if rec.status == "FREED":
            raise SyntaxError(msg(self.lang, "double_free", line=line, name=name))
        if rec.status == "MOVED":
            raise SyntaxError(msg(self.lang, "free_moved", line=line, name=name, moved_to=rec.moved_to))
        rec.status = "FREED"
        return rec.is_array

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


def strip_inline_comment(line: str) -> str:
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
                return line[:i].rstrip()
        i += 1
    return line


def load_generator(gen_module_name: str = "genCpp", lang: str = "eng") -> Any:
    norm_lang = normalize_lang(lang)
    clean_pkg = gen_module_name.strip()
    if clean_pkg.endswith(".py"):
        clean_pkg = clean_pkg[:-3]

    candidates = [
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
        self.imported_modules: Set[str] = set()
        self.extension_blocks: List[str] = []
        self.mem_tracker: MemoryTracker = MemoryTracker(lang=self.lang)
        self._has_return_in_scope: bool = False

    def parse_import(self, line: str, line_num: int) -> None:
        m = re.match(r"^import\s+(.+?)\s*;?$", line)
        if not m:
            raise SyntaxError(msg(self.lang, "bad_import", line=line_num, text=line))

        target = m.group(1).strip().strip('"').strip("'")
        if not target or target in self.imported_modules:
            return
        self.imported_modules.add(target)

        base_name = target[:-4] if target.endswith(".cpp") else target
        cpp_ext_path = self.extension_dir / f"{base_name}.cpp"
        hpp_path = self.extension_dir / f"{base_name}.hpp"
        h_path = self.extension_dir / f"{base_name}.h"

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
            self.abstracts.update(sub.abstracts)
            self.user_funcs.update(sub.user_funcs)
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

    def _split_top_level_args(self, args_str: str) -> List[str]:
        parts: List[str] = []
        current: List[str] = []
        depth = 0
        in_str = False
        str_char = ""
        for ch in args_str:
            if in_str:
                current.append(ch)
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

    def parse_def_block(self, lines: List[str], start_idx: int) -> int:
        header = strip_inline_comment(lines[start_idx]).strip()
        line_num = start_idx + 1
        m = re.match(r"^def\s+([A-Za-z_][A-Za-z0-9_-]*)\s*\(([^)]*)\)\s*:$", header)
        if not m:
            raise SyntaxError(msg(self.lang, "bad_def", line=line_num, header=header))

        raw_name = m.group(1)
        ident_name = sanitize_ident(raw_name)
        params = self._parse_param_list(m.group(2), line_num)
        base_indent = self._get_indent(lines[start_idx])

        saved_vars = self.declared_vars.copy()
        saved_tracker = self.mem_tracker
        saved_has_return = self._has_return_in_scope

        self.declared_vars = {p.name: "auto" for p in params}
        self.mem_tracker = MemoryTracker(lang=self.lang)
        self._has_return_in_scope = False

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
        self.mem_tracker = saved_tracker
        self._has_return_in_scope = saved_has_return

        self.user_funcs[raw_name] = UserFuncDef(
            raw_name=raw_name,
            ident_name=ident_name,
            params=params,
            has_return=has_return,
            body=body_lines,
        )
        return next_idx

    def parse_abstract_block(self, lines: List[str], start_idx: int) -> int:
        header = strip_inline_comment(lines[start_idx]).strip()
        line_num = start_idx + 1
        m = re.match(r"^CREATE\s+(AF|AC)\s+([A-Za-z0-9_-]+)\s*\(([^)]*)\)\s*:$", header)
        if not m:
            raise SyntaxError(msg(self.lang, "bad_create", line=line_num, header=header))

        kind = m.group(1)
        raw_name = m.group(2)
        ident_name = sanitize_ident(raw_name)
        params = self._parse_param_list(m.group(3), line_num)
        base_indent = self._get_indent(lines[start_idx])

        if kind == "AC":
            steps: List[ArgStep] = []
            idx = start_idx + 1
            while idx < len(lines):
                raw = lines[idx]
                raw_no_comment = strip_inline_comment(raw)
                stripped = raw_no_comment.strip()
                if not stripped:
                    idx += 1
                    continue
                if self._get_indent(raw) > base_indent:
                    step_m = re.match(
                        r'^"([^"]+)"\s*=\s*arg\(\s*"([^"]*)"\s*,\s*([A-Za-z0-9_-]+)\s*\)\s*;?$',
                        stripped,
                    )
                    if not step_m:
                        raise SyntaxError(msg(self.lang, "ac_only_arg", line=idx + 1))
                    steps.append(
                        ArgStep(
                            key=step_m.group(1),
                            description=step_m.group(2),
                            var_name=sanitize_ident(step_m.group(3)),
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
            )
            return idx

        saved_vars = self.declared_vars.copy()
        saved_tracker = self.mem_tracker
        saved_has_return = self._has_return_in_scope

        self.declared_vars = {p.name: "auto" for p in params}
        self.mem_tracker = MemoryTracker(lang=self.lang)
        self._has_return_in_scope = False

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
        self.mem_tracker = saved_tracker
        self._has_return_in_scope = saved_has_return

        self.abstracts[raw_name] = AbstractDef(
            kind=kind,
            raw_name=raw_name,
            ident_name=ident_name,
            params=params,
            body=body_lines,
        )
        return next_idx

    def _check_expr_memory(self, expr: str, line_num: int) -> None:
        cleaned = re.sub(r"""(?:"[^"]*"|'[^']*')""", "", expr)
        for ident_m in re.finditer(r"\b([A-Za-z_][A-Za-z0-9_-]*)\b", cleaned):
            ident = sanitize_ident(ident_m.group(1))
            self.mem_tracker.check_readable(ident, line_num)

    def format_expr(self, expr: str, line_num: int = 0) -> Tuple[str, str]:
        expr = expr.strip()
        if line_num > 0:
            self._check_expr_memory(expr, line_num)

        vec2_m = re.match(r"^Vec2\s*\{(.*)\}$", expr)
        if vec2_m:
            args_list = self._split_top_level_args(vec2_m.group(1))
            if len(args_list) != 2:
                raise SyntaxError(msg(self.lang, "vec2_args", line=line_num, count=len(args_list)))
            formatted_args = [self.format_expr(a, line_num)[0] for a in args_list]
            return self.generator.format_vec2(formatted_args)

        vec3_m = re.match(r"^Vec3\s*\{(.*)\}$", expr)
        if vec3_m:
            args_list = self._split_top_level_args(vec3_m.group(1))
            if len(args_list) not in (2, 3):
                raise SyntaxError(msg(self.lang, "vec3_args", line=line_num, count=len(args_list)))
            formatted_args = [self.format_expr(a, line_num)[0] for a in args_list]
            return self.generator.format_vec3(formatted_args)

        func_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*\((.*)\)$", expr)
        if func_m:
            raw_fn = func_m.group(1)
            args_str = func_m.group(2).strip()
            args_list = self._split_top_level_args(args_str) if args_str else []
            formatted_args = [self.format_expr(a, line_num)[0] for a in args_list]
            return self.generator.format_call(raw_fn, sanitize_ident(raw_fn), formatted_args)

        if (expr.startswith('"') and expr.endswith('"')) or (expr.startswith("'") and expr.endswith("'")):
            inner = expr[1:-1]
            return self.generator.format_string(inner)

        if expr in ("true", "false"):
            return self.generator.format_bool(expr)

        neg_m = re.match(r"^-(\d+(?:\.\d+)?)$", expr)
        if neg_m:
            return self.generator.format_negative_number(neg_m.group(1))

        if re.match(r"^\d+$", expr):
            return self.generator.format_int(expr)
        if re.match(r"^\d+\.\d+$", expr):
            return self.generator.format_float(expr)

        if any(op in expr for op in ("+", "-", "*", "/", "%")):
            return self.generator.format_binary_expr(expr, sanitize_ident)

        ident = sanitize_ident(expr)
        if ident in self.declared_vars:
            return ident, self.declared_vars[ident]

        return ident, "auto"

    def format_condition(self, cond: str, line_num: int) -> Tuple[str, List[str]]:
        cond = cond.strip()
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

        if re.match(r"^[A-Za-z_][A-Za-z0-9_-]*$", cond) and cond not in ("true", "false"):
            var_name = sanitize_ident(cond)
            if var_name not in self.declared_vars:
                undeclared_flags.append(var_name)
                self.declared_vars[var_name] = self.generator.bool_type()
            return f"({var_name})", undeclared_flags

        return f"({cond})", undeclared_flags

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
                self.mem_tracker.move_to(arg_ident, raw_name, line_num)
            else:
                self.mem_tracker.check_readable(arg_ident, line_num)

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
        idx = start_idx

        while idx < len(lines):
            raw = lines[idx]
            raw_trimmed = raw.strip()
            line_num = idx + 1

            if not raw_trimmed:
                idx += 1
                continue

            cur_indent = self._get_indent(raw)
            if cur_indent < base_indent:
                break

            if raw_trimmed.startswith("//"):
                idx += 1
                continue

            stripped = strip_inline_comment(raw).strip()
            if not stripped:
                idx += 1
                continue

            if allow_arg_step:
                step_m = re.match(
                    r'^"([^"]+)"\s*=\s*arg\(\s*"([^"]*)"\s*,\s*([A-Za-z0-9_-]+)\s*\)\s*;?$',
                    stripped,
                )
                if step_m:
                    self.ai_tasks_count += 1
                    out.append(
                        self.generator.emit_ai_step(
                            target_indent,
                            step_m.group(1),
                            step_m.group(2),
                            sanitize_ident(step_m.group(3)),
                        )
                    )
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
                    out.append(self.generator.emit_return(target_indent, expr_code))
                else:
                    out.append(self.generator.emit_return(target_indent, None))
                idx += 1
                continue

            if stripped.startswith("import "):
                self.parse_import(stripped, line_num)
                idx += 1
                continue

            if stripped.startswith("def "):
                if base_indent > 0:
                    raise SyntaxError(msg(self.lang, "nested_def", line=line_num))
                idx = self.parse_def_block(lines, idx)
                continue

            if stripped.startswith("CREATE AF ") or stripped.startswith("CREATE AC "):
                if base_indent > 0:
                    raise SyntaxError(msg(self.lang, "nested_create", line=line_num))
                idx = self.parse_abstract_block(lines, idx)
                continue

            alloc_m = re.match(r"^ALLOC\s+([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*(.+?)\s*;?$", stripped)
            if alloc_m:
                var_name = sanitize_ident(alloc_m.group(1))
                rhs = alloc_m.group(2).strip()

                arr_m = re.match(r"^([A-Za-z_][A-Za-z0-9_:<>*]*)\s*\[(.+)\]$", rhs)
                obj_m = re.match(r"^([A-Za-z_][A-Za-z0-9_:<>*]*)\s*\((.*)\)$", rhs)

                if arr_m:
                    elem_type = arr_m.group(1).strip()
                    size_code, _ = self.format_expr(arr_m.group(2), line_num)
                    self.mem_tracker.alloc(var_name, is_array=True, elem_type=elem_type, line=line_num)
                    line_code, ptr_type = self.generator.emit_alloc_array(
                        target_indent, var_name, elem_type, size_code
                    )
                    self.declared_vars[var_name] = ptr_type
                    out.append(line_code)
                elif obj_m:
                    elem_type = obj_m.group(1).strip()
                    args_str = obj_m.group(2).strip()
                    args_list = self._split_top_level_args(args_str) if args_str else []
                    formatted_args = [self.format_expr(a, line_num)[0] for a in args_list]
                    self.mem_tracker.alloc(var_name, is_array=False, elem_type=elem_type, line=line_num)
                    line_code, ptr_type = self.generator.emit_alloc_obj(
                        target_indent, var_name, elem_type, formatted_args
                    )
                    self.declared_vars[var_name] = ptr_type
                    out.append(line_code)
                else:
                    raise SyntaxError(msg(self.lang, "bad_alloc", line=line_num))
                idx += 1
                continue

            free_m = re.match(r"^FREE\s+([A-Za-z_][A-Za-z0-9_-]*)\s*;?$", stripped)
            if free_m:
                var_name = sanitize_ident(free_m.group(1))
                is_array = self.mem_tracker.free(var_name, line_num)
                out.extend(self.generator.emit_free(target_indent, var_name, is_array))
                idx += 1
                continue

            call_ac_m = re.match(r"^CALL\s+AC\s+([A-Za-z0-9_-]+)\s*\((.*)\)\s*:$", stripped)
            if call_ac_m:
                raw_name = call_ac_m.group(1)
                args_raw = call_ac_m.group(2)
                ident_name = sanitize_ident(raw_name)
                args_list = self._split_top_level_args(args_raw)
                self._apply_call_ownership(raw_name, args_list, line_num)
                formatted_args = [self.format_expr(a, line_num)[0] for a in args_list]

                out.append(self.generator.emit_call_ac_open(target_indent, ident_name, formatted_args))
                body_lines, next_idx = self.parse_statements(
                    lines,
                    idx + 1,
                    cur_indent + 1,
                    target_indent + "    ",
                    in_call_ac=True,
                    allow_arg_step=allow_arg_step,
                    allow_return=allow_return,
                )
                out.extend(body_lines)
                out.append(self.generator.emit_block_close(target_indent))
                idx = next_idx
                continue

            call_af_m = re.match(r"^CALL\s+AF\s+([A-Za-z0-9_-]+)\s*\((.*)\)\s*;?$", stripped)
            if call_af_m:
                raw_name = call_af_m.group(1)
                args_raw = call_af_m.group(2)
                ident_name = sanitize_ident(raw_name)
                args_list = self._split_top_level_args(args_raw)
                self._apply_call_ownership(raw_name, args_list, line_num)
                formatted_args = [self.format_expr(a, line_num)[0] for a in args_list]
                out.append(self.generator.emit_call_af(target_indent, ident_name, formatted_args))
                idx += 1
                continue

            print_m = re.match(r"^print\s*\((.*)\)\s*;?$", stripped)
            if print_m:
                args_raw = print_m.group(1).strip()
                if not args_raw:
                    out.append(self.generator.emit_print(target_indent, []))
                else:
                    args_list = self._split_top_level_args(args_raw)
                    formatted_parts = [self.format_expr(a, line_num)[0] for a in args_list]
                    out.append(self.generator.emit_print(target_indent, formatted_parts))
                idx += 1
                continue

            input_m = re.match(r"^input\s*\((.*)\)\s*;?$", stripped)
            if input_m:
                args_raw = input_m.group(1).strip()
                if not args_raw:
                    out.extend(self.generator.emit_input_empty(target_indent))
                else:
                    args_list = self._split_top_level_args(args_raw)
                    for arg in args_list:
                        if (arg.startswith('"') and arg.endswith('"')) or (
                            arg.startswith("'") and arg.endswith("'")
                        ):
                            prompt_code, _ = self.format_expr(arg, line_num)
                            out.extend(self.generator.emit_input_prompt(target_indent, prompt_code))
                        else:
                            var_name = sanitize_ident(arg)
                            self.mem_tracker.check_readable(var_name, line_num)
                            is_new = var_name not in self.declared_vars
                            lines_emitted, str_type = self.generator.emit_input_var(
                                target_indent, var_name, is_new
                            )
                            if is_new:
                                self.declared_vars[var_name] = str_type
                            out.extend(lines_emitted)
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
                out.append(self.generator.emit_while_open(target_indent, cond_code))
                body_lines, next_idx = self.parse_statements(
                    lines,
                    idx + 1,
                    cur_indent + 1,
                    target_indent + "    ",
                    in_call_ac=in_call_ac,
                    allow_arg_step=allow_arg_step,
                    allow_return=allow_return,
                )
                out.extend(body_lines)
                out.append(self.generator.emit_block_close(target_indent))
                self.mem_tracker = MemoryTracker.verify_loop_invariance(
                    before_loop, self.mem_tracker, line_num
                )
                idx = next_idx
                continue

            for_m = re.match(
                r"^for\s+([A-Za-z_][A-Za-z0-9_-]*)\s+in\s+range\s*\((.+)\)\s*:$",
                stripped,
            )
            if for_m:
                loop_var = sanitize_ident(for_m.group(1))
                range_args_raw = self._split_top_level_args(for_m.group(2))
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
                out.append(
                    self.generator.emit_for_range_open(target_indent, loop_var, r_start, r_stop, r_step)
                )
                body_lines, next_idx = self.parse_statements(
                    lines,
                    idx + 1,
                    cur_indent + 1,
                    target_indent + "    ",
                    in_call_ac=in_call_ac,
                    allow_arg_step=allow_arg_step,
                    allow_return=allow_return,
                )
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

            if_m = re.match(r"^if\s+(.+)\s*:$", stripped)
            if if_m:
                cond_code, undeclared = self.format_condition(if_m.group(1), line_num)
                if in_call_ac:
                    for flag in undeclared:
                        self.ai_tasks_count += 1
                        out.extend(self.generator.emit_context_flag(target_indent, flag))

                base_tracker = self.mem_tracker
                if_tracker = base_tracker.clone()
                else_tracker = base_tracker.clone()

                self.mem_tracker = if_tracker
                out.append(self.generator.emit_if_open(target_indent, cond_code))
                body_lines, next_idx = self.parse_statements(
                    lines,
                    idx + 1,
                    cur_indent + 1,
                    target_indent + "    ",
                    in_call_ac=in_call_ac,
                    allow_arg_step=allow_arg_step,
                    allow_return=allow_return,
                )
                out.extend(body_lines)
                out.append(self.generator.emit_block_close(target_indent))
                idx = next_idx

                if idx < len(lines):
                    next_raw = lines[idx]
                    if (
                        strip_inline_comment(next_raw).strip() == "else:"
                        and self._get_indent(next_raw) == cur_indent
                    ):
                        self.mem_tracker = else_tracker
                        out.append(self.generator.emit_else_open(target_indent))
                        else_lines, after_else_idx = self.parse_statements(
                            lines,
                            idx + 1,
                            cur_indent + 1,
                            target_indent + "    ",
                            in_call_ac=in_call_ac,
                            allow_arg_step=allow_arg_step,
                            allow_return=allow_return,
                        )
                        out.extend(else_lines)
                        out.append(self.generator.emit_block_close(target_indent))
                        idx = after_else_idx

                self.mem_tracker = MemoryTracker.merge_branches(if_tracker, else_tracker, line_num)
                continue

            aug_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*(\+=|-=|\*=|/=|%=)\s*(.+?)\s*;?$", stripped)
            if aug_m:
                var_name = sanitize_ident(aug_m.group(1))
                op = aug_m.group(2)
                rhs_raw = aug_m.group(3)
                if var_name not in self.declared_vars:
                    raise SyntaxError(msg(self.lang, "undeclared_aug", line=line_num, name=var_name, op=op))
                self.mem_tracker.check_readable(var_name, line_num)
                rhs_code, _ = self.format_expr(rhs_raw, line_num)
                out.append(self.generator.emit_aug_assign(target_indent, var_name, op, rhs_code))
                idx += 1
                continue

            assign_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*(.+?)\s*;?$", stripped)
            if assign_m:
                var_name = sanitize_ident(assign_m.group(1))
                rhs_raw = assign_m.group(2)
                rhs_code, inferred_type = self.format_expr(rhs_raw, line_num)

                if var_name in self.declared_vars:
                    out.append(self.generator.emit_assign(target_indent, var_name, rhs_code))
                else:
                    self.declared_vars[var_name] = inferred_type
                    out.append(
                        self.generator.emit_var_decl(target_indent, inferred_type, var_name, rhs_code)
                    )
                idx += 1
                continue

            standalone_call_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*\((.*)\)\s*;?$", stripped)
            if standalone_call_m:
                raw_fn = standalone_call_m.group(1)
                args_raw = standalone_call_m.group(2).strip()
                args_list = self._split_top_level_args(args_raw) if args_raw else []
                self._apply_call_ownership(raw_fn, args_list, line_num)
                expr_code, _ = self.format_expr(stripped.rstrip(";"), line_num)
                out.append(self.generator.emit_standalone_call(target_indent, expr_code))
                idx += 1
                continue

            raise SyntaxError(msg(self.lang, "unknown_stmt", line=line_num, text=stripped))

        return out, idx

    def transpile(self, source: str) -> str:
        self.generator = load_generator(self.gen_module, lang=self.lang)
        self.abstracts = {}
        self.user_funcs = {}
        self.ai_tasks_count = 0
        self.declared_vars = {}
        self.imported_modules = set()
        self.extension_blocks = []
        self.mem_tracker = MemoryTracker(lang=self.lang)
        self._has_return_in_scope = False

        raw_lines = source.splitlines()
        main_body, _ = self.parse_statements(raw_lines, 0, 0, "    ", in_call_ac=False)
        self.mem_tracker.verify_all_freed(msg(self.lang, "scope_main"))

        added_tasks = self.generator.count_abstract_tasks(self.abstracts)
        self.ai_tasks_count += added_tasks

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
