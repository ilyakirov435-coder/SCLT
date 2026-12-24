import copy
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Dict, Optional, Set, Tuple

PROGRAM_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent


@dataclass
class EnvConfig:
    lang: str = "cpp"
    allow: List[str] = field(default_factory=list)
    deny: List[str] = field(default_factory=list)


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
    cpp_name: str
    params: List[ParamDef]
    steps: List[ArgStep] = field(default_factory=list)
    body_cpp: List[str] = field(default_factory=list)


@dataclass
class UserFuncDef:
    raw_name: str
    cpp_name: str
    params: List[ParamDef]
    has_return: bool
    body_cpp: List[str]


@dataclass
class MemRecord:
    status: str
    is_array: bool
    line: int
    cpp_type: str
    moved_to: str = ""


class MemoryTracker:
    def __init__(self):
        self.vars: Dict[str, MemRecord] = {}

    def clone(self) -> "MemoryTracker":
        new_tracker = MemoryTracker()
        new_tracker.vars = copy.deepcopy(self.vars)
        return new_tracker

    def alloc(self, name: str, is_array: bool, cpp_type: str, line: int):
        if name in self.vars and self.vars[name].status == "ALIVE":
            raise SyntaxError(
                f"Строка {line}: Переменная '{name}' уже выделена (утечка памяти при перезаписи)."
            )
        self.vars[name] = MemRecord(
            status="ALIVE",
            is_array=is_array,
            line=line,
            cpp_type=cpp_type,
        )

    def check_readable(self, name: str, line: int):
        if name not in self.vars:
            return
        rec = self.vars[name]
        if rec.status == "FREED":
            raise SyntaxError(
                f"Строка {line}: Обращение к уже освобождённой памяти '{name}' (Use-After-Free)."
            )
        if rec.status == "MOVED":
            raise SyntaxError(
                f"Строка {line}: Обращение к переменной '{name}', права на которую уже переданы в '{rec.moved_to}' (Use-After-Move)."
            )

    def move_to(self, name: str, target_fn: str, line: int):
        if name not in self.vars:
            raise SyntaxError(
                f"Строка {line}: Передача владения '{name}' в '{target_fn}', но память под '{name}' не была выделена через ALLOC."
            )
        rec = self.vars[name]
        if rec.status == "FREED":
            raise SyntaxError(
                f"Строка {line}: Попытка передать уже освобождённую память '{name}' в '{target_fn}'."
            )
        if rec.status == "MOVED":
            raise SyntaxError(
                f"Строка {line}: Повторная передача владения '{name}' в '{target_fn}' (ранее передана в '{rec.moved_to}')."
            )
        rec.status = "MOVED"
        rec.moved_to = target_fn

    def free(self, name: str, line: int) -> bool:
        if name not in self.vars:
            raise SyntaxError(
                f"Строка {line}: Попытка освободить невыделенную переменную '{name}' (нет парного ALLOC)."
            )
        rec = self.vars[name]
        if rec.status == "FREED":
            raise SyntaxError(
                f"Строка {line}: Повторное освобождение памяти '{name}' (Double-Free)."
            )
        if rec.status == "MOVED":
            raise SyntaxError(
                f"Строка {line}: Нельзя вызвать FREE для '{name}' — права владения уже переданы в '{rec.moved_to}'."
            )
        rec.status = "FREED"
        return rec.is_array

    def verify_all_freed(self, scope_label: str = "программы"):
        leaks = [
            f"'{k}' (выделена на строке {v.line})"
            for k, v in self.vars.items()
            if v.status == "ALIVE"
        ]
        if leaks:
            raise SyntaxError(
                f"Утечка памяти в конце {scope_label}! Не освобождены переменные: {', '.join(leaks)}."
            )

    @staticmethod
    def verify_loop_invariance(
        before: "MemoryTracker", after: "MemoryTracker", line: int
    ) -> "MemoryTracker":
        for key, rec_after in after.vars.items():
            if key not in before.vars:
                if rec_after.status == "ALIVE":
                    raise SyntaxError(
                        f"Строка {line}: Утечка памяти в цикле — переменная '{key}' выделяется на каждой итерации без FREE внутри цикла."
                    )
            else:
                rec_before = before.vars[key]
                if rec_before.status != rec_after.status:
                    raise SyntaxError(
                        f"Строка {line}: Небезопасное изменение состояния внешней памяти '{key}' внутри цикла "
                        f"({rec_before.status} -> {rec_after.status} приведёт к Double-Free или Use-After-Free на следующей итерации)."
                    )
        return before.clone()

    @staticmethod
    def merge_branches(
        branch_a: "MemoryTracker", branch_b: "MemoryTracker", line: int
    ) -> "MemoryTracker":
        all_keys = set(branch_a.vars.keys()) | set(branch_b.vars.keys())
        merged = MemoryTracker()

        for key in all_keys:
            in_a = key in branch_a.vars
            in_b = key in branch_b.vars

            if in_a != in_b:
                raise SyntaxError(
                    f"Строка {line}: Расхождение памяти в ветках if/else — переменная '{key}' выделена только в одной из веток."
                )

            rec_a = branch_a.vars[key]
            rec_b = branch_b.vars[key]

            if rec_a.status != rec_b.status:
                raise SyntaxError(
                    f"Строка {line}: Расхождение состояний памяти в ветках if/else для '{key}' "
                    f"(в ветке if: {rec_a.status}, в ветке else: {rec_b.status})."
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


BUILTIN_FUNCS: Dict[str, Tuple[str, str, str]] = {
    "pow": ("std::pow", "<cmath>", "double"),
    "sqrt": ("std::sqrt", "<cmath>", "double"),
    "cbrt": ("std::cbrt", "<cmath>", "double"),
    "hypot": ("std::hypot", "<cmath>", "double"),
    "exp": ("std::exp", "<cmath>", "double"),
    "exp2": ("std::exp2", "<cmath>", "double"),
    "log": ("std::log", "<cmath>", "double"),
    "log10": ("std::log10", "<cmath>", "double"),
    "log2": ("std::log2", "<cmath>", "double"),
    "abs": ("std::abs", "<cmath>", "double"),
    "fmod": ("std::fmod", "<cmath>", "double"),
    "ceil": ("std::ceil", "<cmath>", "double"),
    "floor": ("std::floor", "<cmath>", "double"),
    "round": ("std::round", "<cmath>", "double"),
    "trunc": ("std::trunc", "<cmath>", "double"),
    "fma": ("std::fma", "<cmath>", "double"),
    "gcd": ("std::gcd", "<numeric>", "int"),
    "lcm": ("std::lcm", "<numeric>", "int"),
    "clamp": ("std::clamp", "<algorithm>", "auto"),
}


class ForgeQLTranspiler:
    def __init__(self, extension_dir: Optional[Path] = None):
        self.extension_dir: Path = extension_dir if extension_dir else (PROGRAM_DIR / "extension")
        self.env = EnvConfig()
        self.abstracts: Dict[str, AbstractDef] = {}
        self.user_funcs: Dict[str, UserFuncDef] = {}
        self.ai_tasks_count: int = 0
        self.declared_vars: Dict[str, str] = {}
        self.needs_vec2: bool = False
        self.needs_input_helper: bool = False
        self.auto_includes: Set[str] = set()
        self.custom_includes: List[str] = []
        self.imported_modules: Set[str] = set()
        self.extension_blocks: List[str] = []
        self.mem_tracker: MemoryTracker = MemoryTracker()
        self._has_return_in_scope: bool = False

    def parse_env(self, lines: List[str], start_idx: int) -> int:
        env_lines = []
        idx = start_idx + 1
        while idx < len(lines):
            raw = lines[idx]
            stripped = strip_inline_comment(raw).strip()
            if not stripped:
                idx += 1
                break
            if raw.startswith((" ", "\t")):
                env_lines.append(stripped)
                idx += 1
            else:
                break

        blob = " ".join(env_lines)
        lang_m = re.search(r"LANG\(([^)]+)\)", blob)
        if lang_m:
            self.env.lang = lang_m.group(1).strip()

        allow_m = re.search(r"ALLOW\(([^)]+)\)", blob)
        if allow_m:
            for x in allow_m.group(1).split(","):
                item = x.strip()
                if item and item not in self.env.allow:
                    self.env.allow.append(item)

        deny_m = re.search(r"DENY\(([^)]+)\)", blob)
        if deny_m:
            for x in deny_m.group(1).split(","):
                item = x.strip()
                if item and item not in self.env.deny:
                    self.env.deny.append(item)

        return idx

    def parse_import(self, line: str, line_num: int):
        m = re.match(r"^import\s+(.+?)\s*;?$", line)
        if not m:
            raise SyntaxError(f"Некорректный синтаксис import на строке {line_num}: {line}")

        target = m.group(1).strip().strip('"').strip("'")
        if not target or target in self.imported_modules:
            return
        self.imported_modules.add(target)

        base_name = target
        for ext in (".cpp", ".fql", ".iql"):
            if target.endswith(ext):
                base_name = target[: -len(ext)]
                break

        cpp_ext_path = self.extension_dir / f"{base_name}.cpp"
        fql_path = self.extension_dir / f"{base_name}.fql"
        iql_path = self.extension_dir / f"{base_name}.iql"
        hpp_path = self.extension_dir / f"{base_name}.hpp"
        h_path = self.extension_dir / f"{base_name}.h"

        script_path = (
            cpp_ext_path
            if cpp_ext_path.exists()
            else (fql_path if fql_path.exists() else (iql_path if iql_path.exists() else None))
        )

        if script_path is not None:
            ext_src = script_path.read_text(encoding="utf-8")
            sub = ForgeQLTranspiler(extension_dir=self.extension_dir)
            sub.imported_modules = self.imported_modules
            sub_lines = ext_src.splitlines()
            sub_body, _ = sub.parse_statements(sub_lines, 0, 0, "", in_call_ac=False)
            sub.mem_tracker.verify_all_freed(f"модуля '{script_path.name}'")

            self.auto_includes.update(sub.auto_includes)
            for inc in sub.custom_includes:
                if inc not in self.custom_includes:
                    self.custom_includes.append(inc)
            if sub.needs_vec2:
                self.needs_vec2 = True
            if sub.needs_input_helper:
                self.needs_input_helper = True
            self.abstracts.update(sub.abstracts)
            self.user_funcs.update(sub.user_funcs)
            self.ai_tasks_count += sub.ai_tasks_count
            if sub_body:
                self.extension_blocks.extend(sub_body)
                self.extension_blocks.append("")
        elif hpp_path.exists():
            inc_str = f'#include "{hpp_path.as_posix()}"'
            if inc_str not in self.custom_includes:
                self.custom_includes.append(inc_str)
        elif h_path.exists():
            inc_str = f'#include "{h_path.as_posix()}"'
            if inc_str not in self.custom_includes:
                self.custom_includes.append(inc_str)
        else:
            clean_mod = sanitize_ident(base_name)
            inc_str = f"#include <{clean_mod}>"
            if inc_str not in self.custom_includes:
                self.custom_includes.append(inc_str)

    def _split_top_level_args(self, args_str: str) -> List[str]:
        parts = []
        current = []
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
                raise SyntaxError(f"Некорректный параметр '{p}' на строке {line_num}")
        return params

    def parse_def_block(self, lines: List[str], start_idx: int) -> int:
        header = strip_inline_comment(lines[start_idx]).strip()
        line_num = start_idx + 1
        m = re.match(r"^def\s+([A-Za-z_][A-Za-z0-9_-]*)\s*\(([^)]*)\)\s*:$", header)
        if not m:
            raise SyntaxError(f"Некорректный заголовок функции def на строке {line_num}: {header}")

        raw_name = m.group(1)
        cpp_name = sanitize_ident(raw_name)
        params = self._parse_param_list(m.group(2), line_num)
        base_indent = self._get_indent(lines[start_idx])

        saved_vars = self.declared_vars.copy()
        saved_tracker = self.mem_tracker
        saved_has_return = self._has_return_in_scope

        self.declared_vars = {p.name: "auto" for p in params}
        self.mem_tracker = MemoryTracker()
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
        self.mem_tracker.verify_all_freed(f"функции '{raw_name}'")
        has_return = self._has_return_in_scope

        self.declared_vars = saved_vars
        self.mem_tracker = saved_tracker
        self._has_return_in_scope = saved_has_return

        self.user_funcs[raw_name] = UserFuncDef(
            raw_name=raw_name,
            cpp_name=cpp_name,
            params=params,
            has_return=has_return,
            body_cpp=body_lines,
        )
        return next_idx

    def parse_abstract_block(self, lines: List[str], start_idx: int) -> int:
        header = strip_inline_comment(lines[start_idx]).strip()
        line_num = start_idx + 1
        m = re.match(r"^CREATE\s+(AF|AC)\s+([A-Za-z0-9_-]+)\s*\(([^)]*)\)\s*:$", header)
        if not m:
            raise SyntaxError(f"Некорректный заголовок CREATE на строке {line_num}: {header}")

        kind = m.group(1)
        raw_name = m.group(2)
        cpp_name = sanitize_ident(raw_name)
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
                        raise SyntaxError(
                            f"Строка {idx + 1}: Внутри CREATE AC разрешены только шаги arg(...) (исполняемые команды допустимы только в CREATE AF)."
                        )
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
                cpp_name=cpp_name,
                params=params,
                steps=steps,
            )
            return idx

        saved_vars = self.declared_vars.copy()
        saved_tracker = self.mem_tracker
        saved_has_return = self._has_return_in_scope

        self.declared_vars = {p.name: "auto" for p in params}
        self.mem_tracker = MemoryTracker()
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
        self.mem_tracker.verify_all_freed(f"AF '{raw_name}'")

        self.declared_vars = saved_vars
        self.mem_tracker = saved_tracker
        self._has_return_in_scope = saved_has_return

        self.abstracts[raw_name] = AbstractDef(
            kind=kind,
            raw_name=raw_name,
            cpp_name=cpp_name,
            params=params,
            body_cpp=body_lines,
        )
        return next_idx

    def _check_expr_memory(self, expr: str, line_num: int):
        cleaned = re.sub(r"""(?:"[^"]*"|'[^']*')""", "", expr)
        for ident_m in re.finditer(r"\b([A-Za-z_][A-Za-z0-9_-]*)\b", cleaned):
            ident = sanitize_ident(ident_m.group(1))
            self.mem_tracker.check_readable(ident, line_num)

    def format_expr(self, expr: str, line_num: int = 0) -> Tuple[str, str]:
        expr = expr.strip()
        if line_num > 0:
            self._check_expr_memory(expr, line_num)

        func_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*\((.*)\)$", expr)
        if func_m:
            raw_fn = func_m.group(1)
            args_str = func_m.group(2).strip()
            args_list = self._split_top_level_args(args_str) if args_str else []
            formatted_args = [self.format_expr(a, line_num)[0] for a in args_list]

            if raw_fn == "input":
                self.auto_includes.add("<iostream>")
                self.auto_includes.add("<string>")
                self.needs_input_helper = True
                return f"forgeql_input({', '.join(formatted_args)})", "std::string"

            if raw_fn in BUILTIN_FUNCS:
                cpp_fn, header, ret_type = BUILTIN_FUNCS[raw_fn]
                self.auto_includes.add(header)
                return f"{cpp_fn}({', '.join(formatted_args)})", ret_type

            cpp_fn = sanitize_ident(raw_fn)
            return f"{cpp_fn}({', '.join(formatted_args)})", "auto"

        tuple_m = re.match(r"^\(([^,]+),\s*([^)]+)\)$", expr)
        if tuple_m:
            self.needs_vec2 = True
            x_cpp, _ = self.format_expr(tuple_m.group(1), line_num)
            y_cpp, _ = self.format_expr(tuple_m.group(2), line_num)
            return f"Vec2{{static_cast<double>({x_cpp}), static_cast<double>({y_cpp})}}", "Vec2"

        if (expr.startswith('"') and expr.endswith('"')) or (expr.startswith("'") and expr.endswith("'")):
            inner = expr[1:-1]
            return f'"{inner}"', "std::string"

        if expr in ("true", "false"):
            return expr, "bool"

        neg_m = re.match(r"^-(\d+(?:\.\d+)?)$", expr)
        if neg_m:
            num = neg_m.group(1)
            t = "double" if "." in num else "int"
            return f"-({num})", t

        if re.match(r"^\d+$", expr):
            return expr, "int"
        if re.match(r"^\d+\.\d+$", expr):
            return expr, "double"

        if any(op in expr for op in ("+", "-", "*", "/", "%")):
            def replace_builtin(m_call):
                fn_name = m_call.group(1)
                if fn_name == "input":
                    self.auto_includes.add("<iostream>")
                    self.auto_includes.add("<string>")
                    self.needs_input_helper = True
                    return "forgeql_input("
                if fn_name in BUILTIN_FUNCS:
                    cpp_fn, header, _ = BUILTIN_FUNCS[fn_name]
                    self.auto_includes.add(header)
                    return f"{cpp_fn}("
                return f"{sanitize_ident(fn_name)}("

            transformed = re.sub(r"\b([A-Za-z_][A-Za-z0-9_-]*)\s*\(", replace_builtin, expr)
            return transformed, "auto"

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
                self.declared_vars[var_name] = "bool"
            return f"({var_name} {op} {val})", undeclared_flags

        if re.match(r"^[A-Za-z_][A-Za-z0-9_-]*$", cond) and cond not in ("true", "false"):
            var_name = sanitize_ident(cond)
            if var_name not in self.declared_vars:
                undeclared_flags.append(var_name)
                self.declared_vars[var_name] = "bool"
            return f"({var_name})", undeclared_flags

        return f"({cond})", undeclared_flags

    def _get_indent(self, line: str) -> int:
        expanded = line.replace("\t", "    ")
        return len(expanded) - len(expanded.lstrip(" "))

    def _apply_call_ownership(self, raw_name: str, args_raw_list: List[str], line_num: int):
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
        cpp_indent: str,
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

            if stripped.startswith("@ENV:"):
                idx = self.parse_env(lines, idx)
                continue

            allow_top_m = re.match(r"^ALLOW\(([^)]*)\)\s*;?$", stripped)
            if allow_top_m:
                for x in allow_top_m.group(1).split(","):
                    item = x.strip()
                    if item and item not in self.env.allow:
                        self.env.allow.append(item)
                idx += 1
                continue

            deny_top_m = re.match(r"^DENY\(([^)]*)\)\s*;?$", stripped)
            if deny_top_m:
                for x in deny_top_m.group(1).split(","):
                    item = x.strip()
                    if item and item not in self.env.deny:
                        self.env.deny.append(item)
                idx += 1
                continue

            if allow_arg_step:
                step_m = re.match(
                    r'^"([^"]+)"\s*=\s*arg\(\s*"([^"]*)"\s*,\s*([A-Za-z0-9_-]+)\s*\)\s*;?$',
                    stripped,
                )
                if step_m:
                    self.ai_tasks_count += 1
                    key = step_m.group(1)
                    desc = step_m.group(2)
                    var_name = sanitize_ident(step_m.group(3))
                    out.append(f"{cpp_indent}// [AI_TASK: [{key}] {desc} <{var_name}>]")
                    idx += 1
                    continue

            ret_m = re.match(r"^return(?:\s+(.+?))?\s*;?$", stripped)
            if ret_m:
                if not allow_return:
                    raise SyntaxError(f"Строка {line_num}: Оператор 'return' допустим только внутри функции def.")
                self._has_return_in_scope = True
                expr_raw = ret_m.group(1)
                if expr_raw:
                    expr_cpp, _ = self.format_expr(expr_raw, line_num)
                    out.append(f"{cpp_indent}return {expr_cpp};")
                else:
                    out.append(f"{cpp_indent}return;")
                idx += 1
                continue

            if stripped.startswith("import "):
                self.parse_import(stripped, line_num)
                idx += 1
                continue

            if stripped.startswith("def "):
                if base_indent > 0:
                    raise SyntaxError(f"Строка {line_num}: Вложенные объявления def не поддерживаются.")
                idx = self.parse_def_block(lines, idx)
                continue

            if stripped.startswith("CREATE AF ") or stripped.startswith("CREATE AC "):
                if base_indent > 0:
                    raise SyntaxError(f"Строка {line_num}: Вложенные объявления CREATE не поддерживаются.")
                idx = self.parse_abstract_block(lines, idx)
                continue

            alloc_m = re.match(r"^ALLOC\s+([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*(.+?)\s*;?$", stripped)
            if alloc_m:
                var_name = sanitize_ident(alloc_m.group(1))
                rhs = alloc_m.group(2).strip()

                arr_m = re.match(r"^([A-Za-z_][A-Za-z0-9_:<>*]*)\s*\[(.+)\]$", rhs)
                obj_m = re.match(r"^([A-Za-z_][A-Za-z0-9_:<>*]*)\s*\((.*)\)$", rhs)

                if arr_m:
                    cpp_type = arr_m.group(1).strip()
                    size_cpp, _ = self.format_expr(arr_m.group(2), line_num)
                    self.mem_tracker.alloc(var_name, is_array=True, cpp_type=cpp_type, line=line_num)
                    self.declared_vars[var_name] = f"{cpp_type}*"
                    out.append(f"{cpp_indent}{cpp_type}* {var_name} = new {cpp_type}[{size_cpp}];")
                elif obj_m:
                    cpp_type = obj_m.group(1).strip()
                    args_str = obj_m.group(2).strip()
                    args_list = self._split_top_level_args(args_str) if args_str else []
                    formatted_args = [self.format_expr(a, line_num)[0] for a in args_list]
                    self.mem_tracker.alloc(var_name, is_array=False, cpp_type=cpp_type, line=line_num)
                    self.declared_vars[var_name] = f"{cpp_type}*"
                    out.append(f"{cpp_indent}{cpp_type}* {var_name} = new {cpp_type}({', '.join(formatted_args)});")
                else:
                    raise SyntaxError(
                        f"Некорректный синтаксис ALLOC на строке {line_num}: ожидается Type(args) или Type[size]"
                    )
                idx += 1
                continue

            free_m = re.match(r"^FREE\s+([A-Za-z_][A-Za-z0-9_-]*)\s*;?$", stripped)
            if free_m:
                var_name = sanitize_ident(free_m.group(1))
                is_array = self.mem_tracker.free(var_name, line_num)
                if is_array:
                    out.append(f"{cpp_indent}delete[] {var_name};")
                else:
                    out.append(f"{cpp_indent}delete {var_name};")
                out.append(f"{cpp_indent}{var_name} = nullptr;")
                idx += 1
                continue

            call_ac_m = re.match(r"^CALL\s+AC\s+([A-Za-z0-9_-]+)\s*\((.*)\)\s*:$", stripped)
            if call_ac_m:
                raw_name = call_ac_m.group(1)
                args_raw = call_ac_m.group(2)
                cpp_name = sanitize_ident(raw_name)
                args_list = self._split_top_level_args(args_raw)
                self._apply_call_ownership(raw_name, args_list, line_num)
                formatted_args = [self.format_expr(a, line_num)[0] for a in args_list]

                out.append(f"{cpp_indent}if ({cpp_name}({', '.join(formatted_args)})) {{")
                body_lines, next_idx = self.parse_statements(
                    lines,
                    idx + 1,
                    cur_indent + 1,
                    cpp_indent + "    ",
                    in_call_ac=True,
                    allow_arg_step=allow_arg_step,
                    allow_return=allow_return,
                )
                out.extend(body_lines)
                out.append(f"{cpp_indent}}}")
                idx = next_idx
                continue

            call_af_m = re.match(r"^CALL\s+AF\s+([A-Za-z0-9_-]+)\s*\((.*)\)\s*;?$", stripped)
            if call_af_m:
                raw_name = call_af_m.group(1)
                args_raw = call_af_m.group(2)
                cpp_name = sanitize_ident(raw_name)
                args_list = self._split_top_level_args(args_raw)
                self._apply_call_ownership(raw_name, args_list, line_num)
                formatted_args = [self.format_expr(a, line_num)[0] for a in args_list]
                out.append(f"{cpp_indent}{cpp_name}({', '.join(formatted_args)});")
                idx += 1
                continue

            print_m = re.match(r"^print\s*\((.*)\)\s*;?$", stripped)
            if print_m:
                self.auto_includes.add("<iostream>")
                args_raw = print_m.group(1).strip()
                if not args_raw:
                    out.append(f"{cpp_indent}std::cout << std::endl;")
                else:
                    args_list = self._split_top_level_args(args_raw)
                    formatted_parts = [self.format_expr(a, line_num)[0] for a in args_list]
                    out.append(f"{cpp_indent}std::cout << {' << '.join(formatted_parts)} << std::endl;")
                idx += 1
                continue

            input_m = re.match(r"^input\s*\((.*)\)\s*;?$", stripped)
            if input_m:
                self.auto_includes.add("<iostream>")
                args_raw = input_m.group(1).strip()
                if not args_raw:
                    out.append(f"{cpp_indent}std::cin.get();")
                else:
                    args_list = self._split_top_level_args(args_raw)
                    for arg in args_list:
                        if (arg.startswith('"') and arg.endswith('"')) or (arg.startswith("'") and arg.endswith("'")):
                            self.auto_includes.add("<string>")
                            self.needs_input_helper = True
                            prompt_cpp, _ = self.format_expr(arg, line_num)
                            out.append(f"{cpp_indent}forgeql_input({prompt_cpp});")
                        else:
                            var_name = sanitize_ident(arg)
                            self.mem_tracker.check_readable(var_name, line_num)
                            if var_name not in self.declared_vars:
                                self.auto_includes.add("<string>")
                                self.declared_vars[var_name] = "std::string"
                                out.append(f"{cpp_indent}std::string {var_name};")
                            out.append(f"{cpp_indent}std::cin >> {var_name};")
                idx += 1
                continue

            while_m = re.match(r"^while\s+(.+)\s*:$", stripped)
            if while_m:
                cond_cpp, undeclared = self.format_condition(while_m.group(1), line_num)
                if in_call_ac:
                    for flag in undeclared:
                        self.ai_tasks_count += 1
                        out.append(
                            f"{cpp_indent}// [AI_TASK: контекстный флаг '{flag}' в блоке CALL AC - свяжи с состоянием]"
                        )
                        out.append(f"{cpp_indent}bool {flag} = false;")

                before_loop = self.mem_tracker.clone()
                out.append(f"{cpp_indent}while {cond_cpp} {{")
                body_lines, next_idx = self.parse_statements(
                    lines,
                    idx + 1,
                    cur_indent + 1,
                    cpp_indent + "    ",
                    in_call_ac=in_call_ac,
                    allow_arg_step=allow_arg_step,
                    allow_return=allow_return,
                )
                out.extend(body_lines)
                out.append(f"{cpp_indent}}}")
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
                        f"Строка {line_num}: range() принимает от 1 до 3 аргументов (получено {len(range_args_raw)})."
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

                if r_step is None:
                    for_header = f"for (int {loop_var} = {r_start}; {loop_var} < {r_stop}; ++{loop_var})"
                elif r_step.startswith("-"):
                    for_header = f"for (int {loop_var} = {r_start}; {loop_var} > {r_stop}; {loop_var} += {r_step})"
                else:
                    for_header = f"for (int {loop_var} = {r_start}; {loop_var} < {r_stop}; {loop_var} += {r_step})"

                prev_var_type = self.declared_vars.get(loop_var)
                self.declared_vars[loop_var] = "int"

                before_loop = self.mem_tracker.clone()
                out.append(f"{cpp_indent}{for_header} {{")
                body_lines, next_idx = self.parse_statements(
                    lines,
                    idx + 1,
                    cur_indent + 1,
                    cpp_indent + "    ",
                    in_call_ac=in_call_ac,
                    allow_arg_step=allow_arg_step,
                    allow_return=allow_return,
                )
                out.extend(body_lines)
                out.append(f"{cpp_indent}}}")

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
                cond_cpp, undeclared = self.format_condition(if_m.group(1), line_num)
                if in_call_ac:
                    for flag in undeclared:
                        self.ai_tasks_count += 1
                        out.append(
                            f"{cpp_indent}// [AI_TASK: контекстный флаг '{flag}' в блоке CALL AC - свяжи с состоянием]"
                        )
                        out.append(f"{cpp_indent}bool {flag} = false;")

                base_tracker = self.mem_tracker
                if_tracker = base_tracker.clone()
                else_tracker = base_tracker.clone()

                self.mem_tracker = if_tracker
                out.append(f"{cpp_indent}if {cond_cpp} {{")
                body_lines, next_idx = self.parse_statements(
                    lines,
                    idx + 1,
                    cur_indent + 1,
                    cpp_indent + "    ",
                    in_call_ac=in_call_ac,
                    allow_arg_step=allow_arg_step,
                    allow_return=allow_return,
                )
                out.extend(body_lines)
                out.append(f"{cpp_indent}}}")
                idx = next_idx

                if idx < len(lines):
                    next_raw = lines[idx]
                    if strip_inline_comment(next_raw).strip() == "else:" and self._get_indent(next_raw) == cur_indent:
                        self.mem_tracker = else_tracker
                        out.append(f"{cpp_indent}else {{")
                        else_lines, after_else_idx = self.parse_statements(
                            lines,
                            idx + 1,
                            cur_indent + 1,
                            cpp_indent + "    ",
                            in_call_ac=in_call_ac,
                            allow_arg_step=allow_arg_step,
                            allow_return=allow_return,
                        )
                        out.extend(else_lines)
                        out.append(f"{cpp_indent}}}")
                        idx = after_else_idx

                self.mem_tracker = MemoryTracker.merge_branches(if_tracker, else_tracker, line_num)
                continue

            aug_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*(\+=|-=|\*=|/=|%=)\s*(.+?)\s*;?$", stripped)
            if aug_m:
                var_name = sanitize_ident(aug_m.group(1))
                op = aug_m.group(2)
                rhs_raw = aug_m.group(3)
                if var_name not in self.declared_vars:
                    raise SyntaxError(
                        f"Строка {line_num}: Переменная '{var_name}' не объявлена до операции '{op}'."
                    )
                self.mem_tracker.check_readable(var_name, line_num)
                rhs_cpp, _ = self.format_expr(rhs_raw, line_num)
                out.append(f"{cpp_indent}{var_name} {op} {rhs_cpp};")
                idx += 1
                continue

            assign_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*(.+?)\s*;?$", stripped)
            if assign_m:
                var_name = sanitize_ident(assign_m.group(1))
                rhs_raw = assign_m.group(2)
                rhs_cpp, inferred_type = self.format_expr(rhs_raw, line_num)

                if var_name in self.declared_vars:
                    out.append(f"{cpp_indent}{var_name} = {rhs_cpp};")
                else:
                    self.declared_vars[var_name] = inferred_type
                    out.append(f"{cpp_indent}{inferred_type} {var_name} = {rhs_cpp};")
                idx += 1
                continue

            standalone_call_m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*\((.*)\)\s*;?$", stripped)
            if standalone_call_m:
                raw_fn = standalone_call_m.group(1)
                args_raw = standalone_call_m.group(2).strip()
                args_list = self._split_top_level_args(args_raw) if args_raw else []
                self._apply_call_ownership(raw_fn, args_list, line_num)
                expr_cpp, _ = self.format_expr(stripped.rstrip(";"), line_num)
                out.append(f"{cpp_indent}{expr_cpp};")
                idx += 1
                continue

            raise SyntaxError(f"Неизвестная конструкция на строке {line_num}: {stripped}")

        return out, idx

    def render_user_functions(self) -> List[str]:
        lines: List[str] = []
        for ufunc in self.user_funcs.values():
            tpl_params = ", ".join(f"typename T_{p.name}" for p in ufunc.params)
            fn_params = ", ".join(f"T_{p.name} {p.name}" for p in ufunc.params)
            ret_type = "auto" if ufunc.has_return else "void"

            take_params = [p.name for p in ufunc.params if p.take]
            borrow_params = [p.name for p in ufunc.params if not p.take]

            if tpl_params:
                lines.append(f"template <{tpl_params}>")
            lines.append(f"{ret_type} {ufunc.cpp_name}({fn_params}) {{")

            if take_params:
                lines.append(
                    f"    // [MEMORY_RULE: ПРАВО ВЛАДЕНИЯ (take) передано для: {', '.join(take_params)} - ОБЯЗАТЕЛЬНО освободи через delete / delete[]!]"
                )
            if borrow_params:
                lines.append(
                    f"    // [MEMORY_RULE: ТОЛЬКО ЧТЕНИЕ/ИСПОЛЬЗОВАНИЕ для: {', '.join(borrow_params)} - ЗАПРЕЩЕНО вызывать delete/free!]"
                )

            lines.extend(ufunc.body_cpp)
            lines.append("}")
            lines.append("")
        return lines

    def render_abstract_functions(self) -> List[str]:
        lines: List[str] = []
        for adef in self.abstracts.values():
            tpl_params = ", ".join(f"typename T_{p.name} = int" for p in adef.params)
            fn_params = ", ".join(f"T_{p.name} {p.name} = T_{p.name}{{}}" for p in adef.params)
            ret_type = "void" if adef.kind == "AF" else "bool"

            take_params = [p.name for p in adef.params if p.take]
            borrow_params = [p.name for p in adef.params if not p.take]

            if tpl_params:
                lines.append(f"template <{tpl_params}>")
            lines.append(f"{ret_type} {adef.cpp_name}({fn_params}) {{")

            if take_params:
                lines.append(
                    f"    // [MEMORY_RULE: ПРАВО ВЛАДЕНИЯ (take) передано для: {', '.join(take_params)} - ОБЯЗАТЕЛЬНО освободи через delete / delete[]!]"
                )
            if borrow_params:
                lines.append(
                    f"    // [MEMORY_RULE: ТОЛЬКО ЧТЕНИЕ/ИСПОЛЬЗОВАНИЕ для: {', '.join(borrow_params)} - ЗАПРЕЩЕНО вызывать delete/free!]"
                )

            if adef.kind == "AF":
                lines.extend(adef.body_cpp)
            else:
                for step in adef.steps:
                    self.ai_tasks_count += 1
                    lines.append(
                        f"    // [AI_TASK: {adef.kind} {adef.raw_name} - [{step.key}] {step.description} <{step.var_name}>]"
                    )
                lines.append("    return false;")

            lines.append("}")
            lines.append("")
        return lines

    def transpile(self, source: str) -> str:
        self.env = EnvConfig()
        self.abstracts = {}
        self.user_funcs = {}
        self.ai_tasks_count = 0
        self.declared_vars = {}
        self.needs_vec2 = False
        self.needs_input_helper = False
        self.auto_includes = set()
        self.custom_includes = []
        self.imported_modules = set()
        self.extension_blocks = []
        self.mem_tracker = MemoryTracker()
        self._has_return_in_scope = False

        raw_lines = source.splitlines()
        main_body, _ = self.parse_statements(raw_lines, 0, 0, "    ", in_call_ac=False)
        self.mem_tracker.verify_all_freed("главного блока main()")
        user_defs = self.render_user_functions()
        abstract_defs = self.render_abstract_functions()

        header_lines: List[str] = []

        all_std_includes: List[str] = []
        for inc in self.env.allow:
            formatted = f"#include <{inc}>"
            if formatted not in all_std_includes:
                all_std_includes.append(formatted)
        for inc in sorted(self.auto_includes):
            formatted = f"#include {inc}"
            if formatted not in all_std_includes:
                all_std_includes.append(formatted)

        header_lines.extend(all_std_includes)
        for c_inc in self.custom_includes:
            if c_inc not in header_lines:
                header_lines.append(c_inc)
        if all_std_includes or self.custom_includes:
            header_lines.append("")

        if self.needs_vec2:
            header_lines.extend(
                [
                    "struct Vec2 {",
                    "    double x;",
                    "    double y;",
                    "};",
                    "",
                ]
            )

        if self.needs_input_helper:
            header_lines.extend(
                [
                    'inline std::string forgeql_input(const std::string& prompt = "") {',
                    "    if (!prompt.empty()) std::cout << prompt;",
                    "    std::string val;",
                    "    std::getline(std::cin, val);",
                    "    return val;",
                    "}",
                    "",
                ]
            )

        full_lines = (
            header_lines
            + self.extension_blocks
            + user_defs
            + abstract_defs
            + ["int main() {"]
            + main_body
            + ["    return 0;", "}"]
        )
        return "\n".join(full_lines)


def main():
    if len(sys.argv) < 2:
        print("Использование: python parser.py <input.cpp> [output.cpp]")
        sys.exit(1)

    in_path = sys.argv[1]
    out_path = sys.argv[2] if len(sys.argv) > 2 else in_path

    with open(in_path, "r", encoding="utf-8") as f:
        src = f.read()

    transpiler = ForgeQLTranspiler()
    cpp_code = transpiler.transpile(src)

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(cpp_code + "\n")
    print(f"Сгенерировано: {out_path}")


if __name__ == "__main__":
    main()
