from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple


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
    from langs.genCpp.log import msg, normalize_lang
except ImportError:
    def normalize_lang(lang: Optional[str]) -> str:
        if not lang:
            return "eng"
        val = lang.strip().lower()
        return "ru" if val in ("ru", "rus", "russian") else "eng"

    def msg(lang: str, key: str, **kwargs) -> str:
        defaults = {
            "decomp_usage": "Использование: python decompiler.py <input.cpp> [output.cpp]"
            if normalize_lang(lang) == "ru"
            else "Usage: python decompiler.py <input.cpp> [output.cpp]",
            "decomp_done": "Декомпилировано: {out_path}"
            if normalize_lang(lang) == "ru"
            else "Decompiled: {out_path}",
            "decomp_not_cpp": "Ошибка: передан исходный код SCLT вместо скомпилированного C++."
            if normalize_lang(lang) == "ru"
            else "Error: SCLT source code provided instead of compiled C++.",
        }
        tmpl = defaults.get(key, key)
        return tmpl.format(**kwargs) if kwargs else tmpl


HELPER_FN_MAP: Dict[str, str] = {
    "sclt_input": "input",
    "sclt_read_file": "read_file",
    "sclt_read_lines": "read_lines",
    "sclt_write_file": "write_file",
    "sclt_append_file": "append_file",
    "sclt_file_exists": "file_exists",
    "sclt_find_files": "find_files",
    "sclt_contains": "contains",
    "sclt_read_line": "read_line",
    "sclt_write": "write",
}

HELPER_DEFS_PREFIXES = (
    "inline std::string sclt_input",
    "inline std::string sclt_read_file",
    "inline std::vector<std::string> sclt_read_lines",
    "inline bool sclt_write_file",
    "inline bool sclt_append_file",
    "inline bool sclt_file_exists",
    "inline std::vector<std::string> sclt_find_files",
    "inline bool sclt_contains",
    "inline std::string sclt_read_line",
    "inline void sclt_write",
)


def _sanitize_ident(name: str) -> str:
    return name.strip().replace("-", "_")


class SCLTDecompiler:
    def __init__(self, lang: str = "eng") -> None:
        self.lang: str = normalize_lang(lang)
        self.trigger_names: Set[str] = set()
        self.user_func_names: Set[str] = set()
        self.imported_symbols: Set[str] = set()
        self.imported_modules: Set[str] = set()
        self.ident_to_raw: Dict[str, str] = {}
        self.marked_imports: List[str] = []
        self.extra_includes: List[str] = []

    def _restore_ident(self, ident: str) -> str:
        return self.ident_to_raw.get(ident, ident)

    def _is_service_comment(self, stripped: str) -> bool:
        """Проверяет, является ли комментарий внутренним служебным маркером компилятора."""
        return stripped.startswith((
            "// [SCLT_IMPORT:",
            "// [SCLT_FROM:",
            "// [MEMORY_RULE:",
            "// [SCLT:",
            "// [SCLT_TRIGGER:",
        ))

    def _validate_cpp_input(self, raw_lines: List[str]) -> None:
        """Проверяет, что на вход подан C++, а не исходный код на SCLT (защита от вывода одних комментариев)."""
        has_cpp_markers = False
        has_dsl_markers = False

        for line in raw_lines:
            s = line.strip()
            if not s or s.startswith("//"):
                continue
            if s.startswith("#include") or "int main(" in s or s.endswith("{"):
                has_cpp_markers = True
            if re.match(
                r"^(?:abstract|func|trigger|create\s+(?:afunc|aclass)|def)\s+[A-Za-z_][A-Za-z0-9_-]*\s*\(.*\)\s*:$",
                s,
            ):
                has_dsl_markers = True

        if has_dsl_markers and not has_cpp_markers:
            raise ValueError(msg(self.lang, "decomp_not_cpp"))

    def _collect_module_symbols(self, mod_name: str) -> Set[str]:
        """Считывает имена функций, шаблонов, триггеров и констант из extension/<mod_name>.cpp."""
        symbols: Set[str] = set()
        base_name = mod_name[:-4] if mod_name.endswith(".cpp") else mod_name
        ext_dir = PROGRAM_DIR / "extension"
        cpp_ext = ext_dir / f"{base_name}.cpp"
        if not cpp_ext.is_file():
            return symbols
        try:
            text = cpp_ext.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return symbols

        for line in text.splitlines():
            s = line.strip()
            m_decl = re.match(r"^(?:func|abstract|trigger|def)\s+([A-Za-z_][A-Za-z0-9_-]*)\s*\(", s)
            if m_decl:
                raw = m_decl.group(1)
                symbols.add(raw)
                symbols.add(_sanitize_ident(raw))
                continue
            m_const = re.match(r"^const\s+([A-Za-z_][A-Za-z0-9_-]*)\s*=", s)
            if m_const:
                raw = m_const.group(1)
                symbols.add(raw)
                symbols.add(_sanitize_ident(raw))
        return symbols

    def _split_top_level(self, text: str, sep: str = ",") -> List[str]:
        parts: List[str] = []
        current: List[str] = []
        depth = 0
        in_str = False
        str_char = ""
        i = 0
        while i < len(text):
            ch = text[i]
            if in_str:
                current.append(ch)
                if ch == "\\" and i + 1 < len(text):
                    current.append(text[i + 1])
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
                elif text[i : i + len(sep)] == sep and depth == 0:
                    parts.append("".join(current).strip())
                    current = []
                    i += len(sep)
                    continue
                else:
                    current.append(ch)
            i += 1
        if current:
            val = "".join(current).strip()
            if val:
                parts.append(val)
        return parts

    def _convert_logical_ops(self, expr: str) -> str:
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
            if expr[i : i + 2] == "&&":
                out.append(" and ")
                i += 2
                continue
            if expr[i : i + 2] == "||":
                out.append(" or ")
                i += 2
                continue
            if ch == "!" and (i + 1 >= n or expr[i + 1] != "="):
                out.append("not ")
                i += 1
                continue
            out.append(ch)
            i += 1
        res = "".join(out)
        res = re.sub(r"\s{2,}", " ", res)
        return res.strip()

    def _strip_outer_parens(self, expr: str) -> str:
        expr = expr.strip()
        while expr.startswith("(") and expr.endswith(")"):
            depth = 0
            wraps = True
            for i, ch in enumerate(expr):
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0 and i < len(expr) - 1:
                        wraps = False
                        break
            if wraps:
                expr = expr[1:-1].strip()
            else:
                break
        return expr

    def _restore_ai_prompt(self, prompt_text: str) -> str:
        """Восстанавливает аргументы (строки и переменные <var>) из текстового описания AI_EVAL."""
        tokens = re.split(r"(<[A-Za-z_][A-Za-z0-9_]*>)", prompt_text)
        parts: List[str] = []
        for idx_t, tok in enumerate(tokens):
            if not tok:
                continue
            var_m = re.match(r"^<([A-Za-z_][A-Za-z0-9_]*)>$", tok)
            if var_m:
                parts.append(self._restore_ident(var_m.group(1)))
            else:
                # Убираем служебный пробел-разделитель, который компилятор вставляет между частями промпта
                clean_str = tok
                if idx_t > 0 and clean_str.startswith(" "):
                    clean_str = clean_str[1:]
                if idx_t < len(tokens) - 1 and clean_str.endswith(" "):
                    clean_str = clean_str[:-1]
                if clean_str:
                    escaped = clean_str.replace("\\", "\\\\").replace('"', '\\"')
                    parts.append(f'"{escaped}"')
        return f"({', '.join(parts)})" if parts else '("")'

    def _convert_expr(self, expr: str) -> str:
        expr = expr.strip()

        # Замена встроенных выражений /* [AI_EVAL: ...] */ 0 в любом месте выражения (в т.ч. в сравнениях)
        if "/* [AI_EVAL:" in expr:
            expr = re.sub(
                r"/\*\s*\[AI_EVAL:\s*(.+?)\s*\]\s*\*/\s*0\b",
                lambda m: self._restore_ai_prompt(m.group(1)),
                expr,
            )

        vec2_m = re.match(
            r"^Vec2\s*\{\s*static_cast<double>\((.+)\)\s*,\s*static_cast<double>\((.+)\)\s*\}$",
            expr,
        )
        if vec2_m:
            x = self._convert_expr(vec2_m.group(1))
            y = self._convert_expr(vec2_m.group(2))
            return f"Vec2({x}, {y})"

        vec2_simple_m = re.match(r"^Vec2\s*\{(.+)\}$", expr)
        if vec2_simple_m:
            parts = [self._convert_expr(p) for p in self._split_top_level(vec2_simple_m.group(1), ",")]
            return f"Vec2({', '.join(parts)})"

        vec3_m = re.match(
            r"^Vec3\s*\{\s*static_cast<double>\((.+)\)\s*,\s*static_cast<double>\((.+)\)\s*,\s*static_cast<double>\((.+)\)\s*\}$",
            expr,
        )
        if vec3_m:
            x = self._convert_expr(vec3_m.group(1))
            y = self._convert_expr(vec3_m.group(2))
            z = self._convert_expr(vec3_m.group(3))
            return f"Vec3({x}, {y}, {z})"

        vec3_simple_m = re.match(r"^Vec3\s*\{(.+)\}$", expr)
        if vec3_simple_m:
            parts = [self._convert_expr(p) for p in self._split_top_level(vec3_simple_m.group(1), ",")]
            return f"Vec3({', '.join(parts)})"

        vec_lit_m = re.match(r"^std::vector<[^>]+>\s*\{(.*)\}$", expr)
        if vec_lit_m:
            inner = vec_lit_m.group(1).strip()
            parts = [self._convert_expr(p) for p in self._split_top_level(inner, ",")] if inner else []
            return f"[{', '.join(parts)}]"

        neg_m = re.match(r"^-\((\d+(?:\.\d+)?)\)$", expr)
        if neg_m:
            return f"-{neg_m.group(1)}"

        expr = re.sub(
            r"\bstd::(pow|sqrt|cbrt|hypot|exp|exp2|log|log10|log2|abs|fmod|ceil|floor|round|trunc|fma|gcd|lcm|clamp)\b",
            r"\1",
            expr,
        )

        def _repl_call(m_call):
            fn = m_call.group(1)
            if fn in HELPER_FN_MAP:
                return f"{HELPER_FN_MAP[fn]}("
            return f"{self._restore_ident(fn)}("

        expr = re.sub(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(", _repl_call, expr)
        return expr

    def _extract_brace_block(self, lines: List[str], start_idx: int) -> Tuple[List[str], int]:
        depth = 0
        opened = False
        body: List[str] = []
        idx = start_idx

        while idx < len(lines):
            line = lines[idx]
            for ch in line:
                if ch == "{":
                    depth += 1
                    opened = True
                elif ch == "}":
                    depth -= 1

            if opened:
                if idx > start_idx and depth > 0:
                    body.append(line)
                if depth == 0:
                    return body, idx + 1
            idx += 1

        return body, idx

    def _parse_abstract_marker_block(
        self, raw_lines: List[str], start_idx: int, pending_comments: List[str]
    ) -> Tuple[List[str], int]:
        """Восстанавливает блок abstract из спецметок // [SCLT_ABSTRACT: ...]."""
        out: List[str] = []
        if pending_comments:
            out.extend(pending_comments)

        header_line = raw_lines[start_idx].strip()
        m_abs = re.match(r"^//\s*\[SCLT_ABSTRACT:\s*(.+?)\s*\]$", header_line)
        sig = m_abs.group(1) if m_abs else ""
        out.append(f"abstract {sig}:")

        idx = start_idx + 1
        while idx < len(raw_lines):
            st = raw_lines[idx].strip()
            if st == "// [/SCLT_ABSTRACT]":
                idx += 1
                break

            m_cond = re.match(r"^//\s*\[SCLT_CONDITION:\s*(.+?)\s*\]$", st)
            if m_cond:
                out.append(f"    condition({m_cond.group(1)});")
                idx += 1
                continue

            m_act = re.match(r"^//\s*\[SCLT_ACTION:\s*(.+?)\s*\]$", st)
            if m_act:
                out.append(f"    {m_act.group(1)}:")
                idx += 1
                while idx < len(raw_lines):
                    sub = raw_lines[idx].strip()
                    m_raw = re.match(r"^//\s*\[SCLT_ACTION_RAW:\s*(.+?)\s*\]$", sub)
                    if m_raw:
                        stmt = m_raw.group(1)
                        if not stmt.endswith((";", ":")):
                            stmt += ";"
                        out.append(f"        {stmt}")
                        idx += 1
                    else:
                        break
                continue

            idx += 1

        out.append("")
        return out, idx

    def _restore_inherited_func(self, meta_str: str, pending_comments: List[str]) -> List[str]:
        """Восстанавливает func с декораторами @... из метки // [SCLT_FUNC_INHERIT: ...]."""
        out: List[str] = []
        if pending_comments:
            out.extend(pending_comments)

        parts = [p.strip() for p in meta_str.split("|")]
        func_sig = parts[0] if len(parts) > 0 else ""
        decs_part = parts[1] if len(parts) > 1 else ""
        vals_part = parts[2] if len(parts) > 2 else ""

        out.append(f"func {func_sig}:")
        if decs_part:
            for d in decs_part.split(";"):
                d_clean = d.strip()
                if d_clean:
                    if not d_clean.endswith(";"):
                        d_clean += ";"
                    out.append(f"    {d_clean}")
        if vals_part:
            for v in vals_part.split(";"):
                v_clean = v.strip()
                if v_clean and "=" in v_clean:
                    k, val = v_clean.split("=", 1)
                    out.append(f"    {k.strip()} = {val.strip()};")
        out.append("")
        return out

    def _parse_func_params(self, fn_args_raw: str, body_lines: List[str]) -> List[str]:
        take_set: Set[str] = set()
        for bl in body_lines:
            m = re.search(
                r"//\s*\[MEMORY_RULE:\s*(?:ПРАВО ВЛАДЕНИЯ \(take\) передано для|OWNERSHIP \(take\) transferred for):\s*([^\]]+?)\s*[-—]",
                bl,
            )
            if m:
                for p in m.group(1).split(","):
                    take_set.add(p.strip())

        if not fn_args_raw.strip():
            return []

        params_out: List[str] = []
        for raw_param in self._split_top_level(fn_args_raw, ","):
            p = raw_param.split("=")[0].strip()
            tokens = p.split()
            if not tokens:
                continue
            p_name = tokens[-1].lstrip("*&")
            if p_name in take_set:
                params_out.append(f"take {p_name}")
            else:
                params_out.append(p_name)
        return params_out

    def _decompile_statements(
        self, lines: List[str], indent_level: int = 0, in_trigger: bool = False
    ) -> List[str]:
        out: List[str] = []
        indent = "    " * indent_level
        idx = 0

        while idx < len(lines):
            raw = lines[idx]
            stripped = raw.strip()

            if not stripped:
                idx += 1
                continue

            if stripped in ("gen_mem_take", "gen_mem_borrow", "gen_ctx_flag"):
                idx += 1
                continue

            if stripped.startswith("// [MEMORY_RULE:"):
                idx += 1
                continue

            ai_ctx_m = re.match(r"^//\s*\[AI_CONTEXT:\s*(.+?)\s*\]$", stripped)
            if ai_ctx_m:
                out.append(f'{indent}condition("{ai_ctx_m.group(1)}");')
                idx += 1
                continue

            ai_task_assign_m = re.match(
                r"^//\s*\[AI_TASK:\s*(.+?)\s*->\s*<([A-Za-z_][A-Za-z0-9_-]*)>\s*\]$",
                stripped,
            )
            if ai_task_assign_m:
                task_desc = ai_task_assign_m.group(1)
                target_var = ai_task_assign_m.group(2)
                out.append(f'{indent}{target_var} = arg("{task_desc}");')
                if idx + 1 < len(lines) and "// AI_FILL" in lines[idx + 1]:
                    idx += 2
                else:
                    idx += 1
                continue

            ai_task_m = re.match(r"^//\s*\[AI_TASK:\s*(.+?)\s*\]$", stripped)
            if ai_task_m:
                out.append(f'{indent}arg("{ai_task_m.group(1)}");')
                idx += 1
                continue

            if stripped.startswith("//"):
                out.append(f"{indent}{stripped}")
                idx += 1
                continue

            if stripped == "return 0;" and indent_level == 0:
                idx += 1
                continue

            if in_trigger and stripped == "return true;":
                out.append(f"{indent}true;")
                idx += 1
                continue

            if in_trigger and stripped == "return false;":
                if indent_level > 1:
                    out.append(f"{indent}false;")
                idx += 1
                continue

            if stripped == "return;":
                out.append(f"{indent}return;")
                idx += 1
                continue

            if stripped == "break;":
                out.append(f"{indent}break;")
                idx += 1
                continue

            if stripped == "continue;":
                out.append(f"{indent}continue;")
                idx += 1
                continue

            ret_m = re.match(r"^return\s+(.+);$", stripped)
            if ret_m:
                expr = self._convert_expr(ret_m.group(1))
                out.append(f"{indent}return {expr};")
                idx += 1
                continue

            const_m = re.match(
                r"^constexpr\s+(?:std::string_view|auto|int|double|float|bool|[A-Za-z_][A-Za-z0-9_:<>]*)\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+);$",
                stripped,
            )
            if const_m:
                c_name = const_m.group(1)
                rhs = self._convert_expr(const_m.group(2))
                out.append(f"{indent}const {c_name} = {rhs};")
                idx += 1
                continue

            stack_list_m = re.match(
                r"^std::array<([^,>]+),\s*(\d+)>\s+([A-Za-z_][A-Za-z0-9_]*)\s*\{(.*)\};$",
                stripped,
            )
            if stack_list_m:
                size_str = stack_list_m.group(2)
                var_name = stack_list_m.group(3)
                inner = stack_list_m.group(4).strip()
                parts = [self._convert_expr(p) for p in self._split_top_level(inner, ",")] if inner else []
                out.append(f"{indent}stack {var_name}[{size_str}] = [{', '.join(parts)}];")
                idx += 1
                continue

            stack_decl_m = re.match(
                r"^std::array<([^,>]+),\s*(\d+)>\s+([A-Za-z_][A-Za-z0-9_]*);$",
                stripped,
            )
            if stack_decl_m:
                size_str = stack_decl_m.group(2)
                var_name = stack_decl_m.group(3)
                if idx + 1 < len(lines):
                    fill_m = re.match(
                        rf"^{re.escape(var_name)}\.fill\((.+)\);$",
                        lines[idx + 1].strip(),
                    )
                    if fill_m:
                        fill_expr = self._convert_expr(fill_m.group(1))
                        out.append(f"{indent}stack {var_name}[{size_str}] = {fill_expr};")
                        idx += 2
                        continue
                out.append(f"{indent}stack {var_name}[{size_str}] = 0;")
                idx += 1
                continue

            fstream_m = re.match(
                r"^std::fstream\s+([A-Za-z_][A-Za-z0-9_]*)\s*\((.+)\);$",
                stripped,
            )
            if fstream_m:
                var_name = fstream_m.group(1)
                f_args = self._split_top_level(fstream_m.group(2), ",")
                path_expr = self._convert_expr(f_args[0]) if f_args else '""'
                flags_raw = f_args[1] if len(f_args) > 1 else ""
                if "app" in flags_raw:
                    mode = '"a"'
                elif "out" in flags_raw and "in" in flags_raw:
                    mode = '"rw"'
                elif "out" in flags_raw:
                    mode = '"w"'
                else:
                    mode = '"r"'
                out.append(f"{indent}alloc {var_name} = file({path_expr}, {mode});")
                idx += 1
                continue

            fclose_m = re.match(
                r"^if\s*\(\s*([A-Za-z_][A-Za-z0-9_]*)\.is_open\(\)\s*\)\s*\1\.close\(\);$",
                stripped,
            )
            if fclose_m:
                out.append(f"{indent}free {fclose_m.group(1)};")
                idx += 1
                continue

            alloc_arr_m = re.match(
                r"^([A-Za-z_][A-Za-z0-9_:<>*]*)\*\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*new\s+([A-Za-z_][A-Za-z0-9_:<>*]*)\[(.+)\];$",
                stripped,
            )
            if alloc_arr_m:
                var_name = alloc_arr_m.group(2)
                cpp_type = alloc_arr_m.group(3)
                size_expr = self._convert_expr(alloc_arr_m.group(4))
                out.append(f"{indent}alloc {var_name} = {cpp_type}[{size_expr}];")
                idx += 1
                continue

            alloc_val_m = re.match(
                r"^auto\*\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*new\s+[A-Za-z_][A-Za-z0-9_:<>*]*\((.+)\);$",
                stripped,
            )
            if alloc_val_m:
                var_name = alloc_val_m.group(1)
                rhs_expr = self._convert_expr(alloc_val_m.group(2))
                out.append(f"{indent}alloc {var_name} = {rhs_expr};")
                idx += 1
                continue

            alloc_obj_m = re.match(
                r"^([A-Za-z_][A-Za-z0-9_:<>*]*)\*\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*new\s+([A-Za-z_][A-Za-z0-9_:<>*]*)\((.*)\);$",
                stripped,
            )
            if alloc_obj_m:
                var_name = alloc_obj_m.group(2)
                cpp_type = alloc_obj_m.group(3)
                args_raw = alloc_obj_m.group(4).strip()
                args = (
                    [self._convert_expr(a) for a in self._split_top_level(args_raw, ",")]
                    if args_raw
                    else []
                )
                out.append(f"{indent}alloc {var_name} = {cpp_type}({', '.join(args)});")
                idx += 1
                continue

            free_m = re.match(r"^delete(?:\[\])?\s+([A-Za-z_][A-Za-z0-9_]*);$", stripped)
            if free_m:
                var_name = free_m.group(1)
                out.append(f"{indent}free {var_name};")
                if idx + 1 < len(lines) and lines[idx + 1].strip() == f"{var_name} = nullptr;":
                    idx += 2
                else:
                    idx += 1
                continue

            if stripped == "std::cout << std::endl;":
                out.append(f"{indent}print();")
                idx += 1
                continue

            cout_m = re.match(r"^std::cout\s*<<\s*(.+)\s*<<\s*std::endl;$", stripped)
            if cout_m:
                parts = self._split_top_level(cout_m.group(1), "<<")
                conv_parts = [self._convert_expr(p) for p in parts]
                out.append(f"{indent}print({', '.join(conv_parts)});")
                idx += 1
                continue

            if stripped == "std::cin.get();":
                out.append(f"{indent}input();")
                idx += 1
                continue

            fin_m = re.match(r"^sclt_input\((.*)\);$", stripped)
            if fin_m:
                arg = self._convert_expr(fin_m.group(1))
                out.append(f"{indent}input({arg});")
                idx += 1
                continue

            cin_decl_m = re.match(r"^std::string\s+([A-Za-z_][A-Za-z0-9_]*);$", stripped)
            if (
                cin_decl_m
                and idx + 1 < len(lines)
                and lines[idx + 1].strip() == f"std::cin >> {cin_decl_m.group(1)};"
            ):
                out.append(f"{indent}input({cin_decl_m.group(1)});")
                idx += 2
                continue

            cin_m = re.match(r"^std::cin\s*>>\s*([A-Za-z_][A-Za-z0-9_]*);$", stripped)
            if cin_m:
                out.append(f"{indent}input({cin_m.group(1)});")
                idx += 1
                continue

            for_range_m = re.match(
                r"^for\s*\(\s*int\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+?)\s*;\s*\1\s*([<>])\s*(.+?)\s*;\s*(?:\+\+\1|\1\s*\+=\s*(.+?))\s*\)\s*\{$",
                stripped,
            )
            if for_range_m:
                loop_var = for_range_m.group(1)
                start_val = self._convert_expr(for_range_m.group(2))
                stop_val = self._convert_expr(for_range_m.group(4))
                step_val = self._convert_expr(for_range_m.group(5)) if for_range_m.group(5) else None

                if step_val:
                    range_str = f"range({start_val}, {stop_val}, {step_val})"
                elif start_val == "0":
                    range_str = f"range({stop_val})"
                else:
                    range_str = f"range({start_val}, {stop_val})"

                body_lines, next_idx = self._extract_brace_block(lines, idx)
                out.append(f"{indent}for {loop_var} in {range_str}:")
                inner = self._decompile_statements(body_lines, indent_level + 1, in_trigger=in_trigger)
                out.extend(inner if inner else [f"{indent}    continue;"])
                idx = next_idx
                continue

            for_each_m = re.match(
                r"^for\s*\(\s*(?:const\s+)?auto&?\s+([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.+?)\s*\)\s*\{$",
                stripped,
            )
            if for_each_m:
                loop_var = for_each_m.group(1)
                iter_expr = self._convert_expr(for_each_m.group(2))
                body_lines, next_idx = self._extract_brace_block(lines, idx)
                out.append(f"{indent}for {loop_var} in {iter_expr}:")
                inner = self._decompile_statements(body_lines, indent_level + 1, in_trigger=in_trigger)
                out.extend(inner if inner else [f"{indent}    continue;"])
                idx = next_idx
                continue

            while_m = re.match(r"^while\s*\((.+)\)\s*\{$", stripped)
            if while_m:
                cond_inner = self._strip_outer_parens(while_m.group(1))
                cond = self._convert_logical_ops(self._convert_expr(cond_inner))
                body_lines, next_idx = self._extract_brace_block(lines, idx)
                out.append(f"{indent}while {cond}:")
                inner = self._decompile_statements(body_lines, indent_level + 1, in_trigger=in_trigger)
                out.extend(inner if inner else [f"{indent}    continue;"])
                idx = next_idx
                continue

            if_m = re.match(r"^if\s*\((.+)\)\s*\{$", stripped)
            if if_m:
                cond_raw = self._strip_outer_parens(if_m.group(1))
                body_lines, next_idx = self._extract_brace_block(lines, idx)

                trig_call_m = re.match(r"^([A-Za-z0-9_]+)\s*\((.*)\)$", cond_raw)
                if trig_call_m and trig_call_m.group(1) in self.trigger_names:
                    trig_name = self._restore_ident(trig_call_m.group(1))
                    args_raw = trig_call_m.group(2).strip()
                    args = (
                        [self._convert_expr(a) for a in self._split_top_level(args_raw, ",")]
                        if args_raw
                        else []
                    )
                    out.append(f"{indent}{trig_name}({', '.join(args)}):")
                else:
                    cond = self._convert_logical_ops(self._convert_expr(cond_raw))
                    out.append(f"{indent}if {cond}:")

                inner = self._decompile_statements(body_lines, indent_level + 1, in_trigger=in_trigger)
                out.extend(inner if inner else [f"{indent}    continue;"])
                idx = next_idx

                while idx < len(lines):
                    next_st = lines[idx].strip()
                    elif_m = re.match(r"^else\s+if\s*\((.+)\)\s*\{$", next_st)
                    if elif_m:
                        elif_cond_raw = self._strip_outer_parens(elif_m.group(1))
                        elif_cond = self._convert_logical_ops(self._convert_expr(elif_cond_raw))
                        elif_lines, after_elif = self._extract_brace_block(lines, idx)
                        out.append(f"{indent}elif {elif_cond}:")
                        elif_inner = self._decompile_statements(
                            elif_lines, indent_level + 1, in_trigger=in_trigger
                        )
                        out.extend(elif_inner if elif_inner else [f"{indent}    continue;"])
                        idx = after_elif
                    else:
                        break

                if idx < len(lines) and lines[idx].strip() == "else {":
                    else_lines, after_else = self._extract_brace_block(lines, idx)
                    out.append(f"{indent}else:")
                    else_inner = self._decompile_statements(
                        else_lines, indent_level + 1, in_trigger=in_trigger
                    )
                    out.extend(else_inner if else_inner else [f"{indent}    continue;"])
                    idx = after_else
                continue

            typed_assign_m = re.match(
                r"^(?:int|double|float|bool|auto|std::string|Vec2|Vec3|std::vector<[^>]+>|[A-Za-z_][A-Za-z0-9_:<>]*\*?)\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+);$",
                stripped,
            )
            if typed_assign_m:
                var_name = typed_assign_m.group(1)
                rhs = self._convert_expr(typed_assign_m.group(2))
                out.append(f"{indent}{var_name} = {rhs};")
                idx += 1
                continue

            aug_m = re.match(
                r"^([A-Za-z_][A-Za-z0-9_.\[\]]*)\s*(\+=|-=|\*=|/=|%=|&=|\|=|\^=|<<=|>>=)\s*(.+);$",
                stripped,
            )
            if aug_m:
                lhs = self._convert_expr(aug_m.group(1))
                op = aug_m.group(2)
                rhs = self._convert_expr(aug_m.group(3))
                out.append(f"{indent}{lhs} {op} {rhs};")
                idx += 1
                continue

            assign_m = re.match(r"^([A-Za-z_][A-Za-z0-9_.\[\]]*)\s*=\s*(.+);$", stripped)
            if assign_m:
                lhs = self._convert_expr(assign_m.group(1))
                rhs = self._convert_expr(assign_m.group(2))
                out.append(f"{indent}{lhs} = {rhs};")
                idx += 1
                continue

            call_m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*\((.*)\);$", stripped)
            if call_m:
                fn_ident = call_m.group(1)
                fn_raw = HELPER_FN_MAP.get(fn_ident, self._restore_ident(fn_ident))
                args_raw = call_m.group(2).strip()
                args = (
                    [self._convert_expr(a) for a in self._split_top_level(args_raw, ",")]
                    if args_raw
                    else []
                )
                out.append(f"{indent}{fn_raw}({', '.join(args)});")
                idx += 1
                continue

            out.append(f"{indent}{stripped}")
            idx += 1

        return out

    def _prescan_definitions(self, raw_lines: List[str]) -> None:
        """Предварительно собирает имена trigger и func, чтобы обработчики в main корректно распознавались."""
        idx = 0
        pending_trigger_raw: Optional[str] = None
        while idx < len(raw_lines):
            stripped = raw_lines[idx].strip()

            trig_mark_m = re.match(r"^//\s*\[SCLT_TRIGGER:\s*([A-Za-z0-9_-]+)\s*\]$", stripped)
            if trig_mark_m:
                pending_trigger_raw = trig_mark_m.group(1)
                idx += 1
                continue

            fn_m = re.match(r"^(void|bool|auto)\s+([A-Za-z_][A-Za-z0-9_]*)\s*\((.*)\)\s*\{$", stripped)
            if fn_m:
                ret_type = fn_m.group(1)
                fn_ident = fn_m.group(2)
                body_lines, next_idx = self._extract_brace_block(raw_lines, idx)
                if fn_ident != "main":
                    if pending_trigger_raw is not None or ret_type == "bool":
                        self.trigger_names.add(fn_ident)
                        if pending_trigger_raw:
                            self.ident_to_raw[fn_ident] = pending_trigger_raw
                    else:
                        self.user_func_names.add(fn_ident)
                pending_trigger_raw = None
                idx = next_idx
                continue

            if stripped and not stripped.startswith("template <") and not stripped.startswith("//"):
                pending_trigger_raw = None
            idx += 1

    def decompile(self, cpp_source: str) -> str:
        self.trigger_names = set()
        self.user_func_names = set()
        self.imported_symbols = set()
        self.imported_modules = set()
        self.ident_to_raw = {}
        self.marked_imports = []
        self.extra_includes = []

        raw_lines = cpp_source.splitlines()
        self._validate_cpp_input(raw_lines)

        for line in raw_lines:
            st = line.strip()
            imp_m = re.match(r"^//\s*\[SCLT_IMPORT:\s*(.+?)\s*\]$", st)
            if imp_m:
                mod_name = imp_m.group(1)
                self.imported_modules.add(mod_name)
                stmt = f"import {mod_name};"
                if stmt not in self.marked_imports:
                    self.marked_imports.append(stmt)
                self.imported_symbols.update(self._collect_module_symbols(mod_name))
                continue

            from_m = re.match(r"^//\s*\[SCLT_FROM:\s*(.+?)\s*\|\s*(.+?)\s*\]$", st)
            if from_m:
                mod_name = from_m.group(1)
                items_str = from_m.group(2)
                self.imported_modules.add(mod_name)
                stmt = f"from {mod_name} import {items_str};"
                if stmt not in self.marked_imports:
                    self.marked_imports.append(stmt)
                for raw_sym in items_str.split(","):
                    sym = raw_sym.strip()
                    if sym:
                        self.imported_symbols.add(sym)
                        self.imported_symbols.add(_sanitize_ident(sym))
                self.imported_symbols.update(self._collect_module_symbols(mod_name))

        self._prescan_definitions(raw_lines)

        std_helpers = {
            "<iostream>",
            "<string>",
            "<string_view>",
            "<cmath>",
            "<numeric>",
            "<algorithm>",
            "<vector>",
            "<array>",
            "<fstream>",
            "<sstream>",
            "<filesystem>",
        }

        idx = 0
        dsl_globals: List[str] = []
        dsl_abstract_defs: List[str] = []
        dsl_trigger_defs: List[str] = []
        dsl_func_defs: List[str] = []
        seen_defs: Set[str] = set()
        seen_globals: Set[str] = set()
        main_body: List[str] = []
        pending_comments: List[str] = []

        while idx < len(raw_lines):
            stripped = raw_lines[idx].strip()

            if not stripped:
                idx += 1
                continue

            # Восстановление блока abstract из спецметок
            if stripped.startswith("// [SCLT_ABSTRACT:"):
                abs_lines, next_idx = self._parse_abstract_marker_block(
                    raw_lines, idx, pending_comments
                )
                dsl_abstract_defs.extend(abs_lines)
                pending_comments.clear()
                idx = next_idx
                continue

            # Восстановление func с декораторами из метки наследования
            inherit_m = re.match(r"^//\s*\[SCLT_FUNC_INHERIT:\s*(.+?)\s*\]$", stripped)
            if inherit_m:
                func_lines = self._restore_inherited_func(inherit_m.group(1), pending_comments)
                dsl_func_defs.extend(func_lines)
                pending_comments.clear()
                idx += 1
                while idx < len(raw_lines) and not raw_lines[idx].strip().endswith("{"):
                    idx += 1
                if idx < len(raw_lines):
                    _, idx = self._extract_brace_block(raw_lines, idx)
                continue

            # Пропуск дополнительных сгенерированных методов унаследованного func
            if stripped == "// [SCLT_FUNC_INHERIT_PART]":
                pending_comments.clear()
                idx += 1
                while idx < len(raw_lines) and not raw_lines[idx].strip().endswith("{"):
                    idx += 1
                if idx < len(raw_lines):
                    _, idx = self._extract_brace_block(raw_lines, idx)
                continue

            if self._is_service_comment(stripped):
                idx += 1
                continue

            if stripped.startswith("//"):
                pending_comments.append(stripped)
                idx += 1
                continue

            inc_m = re.match(r'^#include\s+([<"][^>"]+[>"])$', stripped)
            if inc_m:
                inc_target = inc_m.group(1)
                if not self.marked_imports and inc_target not in std_helpers:
                    clean_name = inc_target.strip('<>"')
                    if inc_target.startswith('"'):
                        clean_name = Path(clean_name).stem
                    if clean_name not in self.extra_includes:
                        self.extra_includes.append(clean_name)
                idx += 1
                continue

            if stripped in ("struct Vec2 {", "struct Vec3 {"):
                _, idx = self._extract_brace_block(raw_lines, idx)
                continue

            if any(stripped.startswith(pref) for pref in HELPER_DEFS_PREFIXES):
                _, idx = self._extract_brace_block(raw_lines, idx)
                continue

            if stripped.startswith("template <"):
                if idx + 1 < len(raw_lines) and raw_lines[idx + 1].strip().startswith("inline bool sclt_contains"):
                    _, idx = self._extract_brace_block(raw_lines, idx + 1)
                    continue
                if idx + 1 < len(raw_lines) and raw_lines[idx + 1].strip().startswith("inline void sclt_write"):
                    _, idx = self._extract_brace_block(raw_lines, idx + 1)
                    continue
                idx += 1
                if idx >= len(raw_lines):
                    break
                stripped = raw_lines[idx].strip()

            top_const_m = re.match(
                r"^constexpr\s+(?:std::string_view|auto|int|double|float|bool|[A-Za-z_][A-Za-z0-9_:<>]*)\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+);$",
                stripped,
            )
            if top_const_m:
                c_name = top_const_m.group(1)
                if c_name not in self.imported_symbols and c_name not in seen_globals:
                    seen_globals.add(c_name)
                    if pending_comments:
                        dsl_globals.extend(pending_comments)
                    rhs = self._convert_expr(top_const_m.group(2))
                    dsl_globals.append(f"const {c_name} = {rhs};")
                pending_comments.clear()
                idx += 1
                continue

            top_var_m = re.match(
                r"^(?:int|double|float|bool|auto|std::string|Vec2|Vec3|std::vector<[^>]+>)\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+);$",
                stripped,
            )
            if top_var_m:
                v_name = top_var_m.group(1)
                if v_name not in self.imported_symbols and v_name not in seen_globals:
                    seen_globals.add(v_name)
                    if pending_comments:
                        dsl_globals.extend(pending_comments)
                    rhs = self._convert_expr(top_var_m.group(2))
                    dsl_globals.append(f"{v_name} = {rhs};")
                pending_comments.clear()
                idx += 1
                continue

            fn_m = re.match(r"^(void|bool|auto)\s+([A-Za-z_][A-Za-z0-9_]*)\s*\((.*)\)\s*\{$", stripped)
            if fn_m:
                fn_ident = fn_m.group(2)
                fn_args_raw = fn_m.group(3)
                body_lines, next_idx = self._extract_brace_block(raw_lines, idx)

                if fn_ident == "main":
                    if pending_comments:
                        main_body.extend(pending_comments)
                        pending_comments.clear()
                    main_body.extend(self._decompile_statements(body_lines, indent_level=0))
                    idx = next_idx
                    continue

                is_trigger = fn_ident in self.trigger_names
                raw_name = self._restore_ident(fn_ident)

                if (
                    fn_ident in self.imported_symbols
                    or raw_name in self.imported_symbols
                    or fn_ident in seen_defs
                ):
                    pending_comments.clear()
                    idx = next_idx
                    continue

                seen_defs.add(fn_ident)
                target_defs = dsl_trigger_defs if is_trigger else dsl_func_defs
                if pending_comments:
                    target_defs.extend(pending_comments)
                    pending_comments.clear()

                params = self._parse_func_params(fn_args_raw, body_lines)
                param_str = ", ".join(params)

                if is_trigger:
                    target_defs.append(f"trigger {raw_name}({param_str}):")
                    inner = self._decompile_statements(body_lines, indent_level=1, in_trigger=True)
                    target_defs.extend(inner)
                    target_defs.append("")
                else:
                    target_defs.append(f"func {raw_name}({param_str}):")
                    inner = self._decompile_statements(body_lines, indent_level=1, in_trigger=False)
                    target_defs.extend(inner)
                    target_defs.append("")

                idx = next_idx
                continue

            if stripped == "int main() {":
                body_lines, next_idx = self._extract_brace_block(raw_lines, idx)
                if pending_comments:
                    main_body.extend(pending_comments)
                    pending_comments.clear()
                main_body.extend(self._decompile_statements(body_lines, indent_level=0))
                idx = next_idx
                continue

            idx += 1

        result_lines: List[str] = []
        if self.marked_imports:
            result_lines.extend(self.marked_imports)
            result_lines.append("")
        elif self.extra_includes:
            for inc in self.extra_includes:
                result_lines.append(f"import {inc};")
            result_lines.append("")

        if dsl_globals:
            result_lines.extend(dsl_globals)
            result_lines.append("")

        result_lines.extend(dsl_abstract_defs)
        result_lines.extend(dsl_func_defs)
        result_lines.extend(dsl_trigger_defs)
        if pending_comments:
            result_lines.extend(pending_comments)
        result_lines.extend(main_body)

        while result_lines and not result_lines[-1].strip():
            result_lines.pop()

        return "\n".join(result_lines)


def main() -> None:
    lang = normalize_lang(sys.argv[3] if len(sys.argv) > 3 else "eng")
    if len(sys.argv) < 2:
        print(msg(lang, "decomp_usage"))
        sys.exit(1)

    in_path = sys.argv[1]
    out_path = sys.argv[2] if len(sys.argv) > 2 else in_path

    with open(in_path, "r", encoding="utf-8") as f:
        cpp_src = f.read()

    decompiler = SCLTDecompiler(lang=lang)
    dsl_code = decompiler.decompile(cpp_src)

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(dsl_code + "\n")
    print(msg(lang, "decomp_done", out_path=out_path))


if __name__ == "__main__":
    main()
