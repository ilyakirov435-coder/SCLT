"""Подсветка синтаксиса SCLT и C++ (.cpp) в палитрах Light и Dark."""
from __future__ import annotations

import re
import tkinter as tk

SYNTAX_THEMES = {
    "light": {
        "directive": "#c026d3",
        "keyword": "#d946ef",
        "cast": "#3b82f6",
        "string": "#6366f1",
        "number": "#d97706",
        "comment": "#9ca3af",
        "task": "#ea580c",
    },
    "dark": {
        "directive": "#e879f9",
        "keyword": "#f472b6",
        "cast": "#60a5fa",
        "string": "#818cf8",
        "number": "#f59e0b",
        "comment": "#6b7280",
        "task": "#fb923c",
    },
}

COLORS = SYNTAX_THEMES["light"]

_STRING_PAT = r'f?"(?:[^"\\\n]|\\.)*"?|f?\'(?:[^\'\\\n]|\\.)*\'?'
_NUMBER_PAT = r"(?<![A-Za-z0-9_-])(?:0[xX][0-9a-fA-F]+|\d+(?:\.\d+)?)(?![A-Za-z0-9_-])"
_TASK_RE = re.compile(
    r"\[(?:AI_TASK|AI_CONTEXT|AI_EVAL|MEMORY_RULE|SCLT_ABSTRACT|SCLT_CONDITION|"
    r"SCLT_ACTION|SCLT_ACTION_RAW|SCLT_FUNC_INHERIT|SCLT_FUNC_INHERIT_PART|"
    r"SCLT_TRIGGER|SCLT_IMPORT|SCLT_FROM|SCLT|/SCLT_ABSTRACT)[^\n]*"
)

_WB_L = r"(?<![A-Za-z0-9_-])"
_WB_R = r"(?![A-Za-z0-9_-])"

_SCLT_BUILTINS = (
    "str|int|float|double|bool|condition|arg|range|print|input|file|"
    "read_file|read_lines|write_file|append_file|file_exists|find_files|contains|read_line|write|"
    "pow|sqrt|cbrt|hypot|exp|exp2|log|log10|log2|"
    "abs|fmod|ceil|floor|round|trunc|gcd|lcm|clamp|fma"
)

# Единый токенизатор для SCLT: строки и комментарии разбираются за один проход без взаимного наложения
SCLT_TOKEN_RE = re.compile(
    rf"(?P<string>{_STRING_PAT})"
    rf"|(?P<comment>(?://|#)[^\n]*)"
    rf"|(?P<number>{_NUMBER_PAT})"
    rf"|(?P<directive>@[A-Za-z_][A-Za-z0-9_-]*|{_WB_L}(?:alloc|free|import|from|ALLOC|FREE){_WB_R})"
    rf"|(?P<keyword>{_WB_L}(?:abstract|func|trigger|if|elif|else|for|while|in|break|continue|return|"
    rf"and|or|not|print|input|true|false|take|const|stack){_WB_R})"
    rf"|(?P<cast>{_WB_L}(?:{_SCLT_BUILTINS})(?=\s*\()|{_WB_L}(?:Vec2|Vec3){_WB_R})"
)

# Единый токенизатор для C++
CPP_TOKEN_RE = re.compile(
    rf"(?P<string>{_STRING_PAT})"
    rf"|(?P<comment>/\*[\s\S]*?\*/|//[^\n]*)"
    rf"|(?P<directive>^[ \t]*#\w+)"
    rf"|(?P<number>{_NUMBER_PAT})"
    rf"|(?P<keyword>\b(?:int|double|float|bool|void|auto|const|constexpr|return|if|else|while|for|"
    rf"switch|case|break|continue|true|false|namespace|using|struct|class|"
    rf"template|typename|static_cast|new|delete|nullptr|include)\b)"
    rf"|(?P<cast>\bstd\b|\b(?:to_string|stoi|stod|cout|cin|endl|string|string_view|"
    rf"vector|array|fstream|filesystem|Vec2|Vec3|"
    rf"pow|sqrt|cbrt|hypot|exp|exp2|log|log10|log2|abs|fmod|ceil|floor|round|trunc|gcd|lcm|clamp|fma)\b)",
    re.M,
)


class SyntaxHighlighter:
    """Перекрашивает буфер с дебаунсом 40 мс и поддерживает переключение темы."""

    def __init__(self, text: tk.Text, theme: str = "light") -> None:
        self.text = text
        self._theme = theme
        self._token_re = SCLT_TOKEN_RE
        self._job = None
        self.apply_theme(theme)

    def apply_theme(self, theme: str) -> None:
        self._theme = theme
        palette = SYNTAX_THEMES[theme]
        for tag, color in palette.items():
            self.text.tag_configure(tag, foreground=color)
        # task подсвечивается поверх комментариев (маркеры [AI_TASK: ...] и т.д.)
        self.text.tag_raise("task")

    def set_mode(self, mode: str) -> None:
        self._token_re = CPP_TOKEN_RE if mode == "cpp" else SCLT_TOKEN_RE
        self.refresh()

    def schedule(self) -> None:
        if self._job is not None:
            self.text.after_cancel(self._job)
        self._job = self.text.after(40, self.refresh)

    def refresh(self) -> None:
        self._job = None
        src = self.text.get("1.0", "end-1c")
        for tag in SYNTAX_THEMES[self._theme]:
            self.text.tag_remove(tag, "1.0", "end")

        for m in self._token_re.finditer(src):
            tag = m.lastgroup
            if not tag:
                continue
            start, end = m.span()
            self.text.tag_add(tag, f"1.0+{start}c", f"1.0+{end}c")

            # Внутри комментариев дополнительно подсвечиваем служебные маркеры [AI_TASK: ...], [SCLT_...]
            if tag == "comment":
                comment_text = m.group()
                for tm in _TASK_RE.finditer(comment_text):
                    t_start = start + tm.start()
                    t_end = start + tm.end()
                    self.text.tag_add("task", f"1.0+{t_start}c", f"1.0+{t_end}c")
