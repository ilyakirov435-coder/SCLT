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

_STRING_RE = re.compile(r'f?"(?:[^"\\\n]|\\.)*"?|f?\'(?:[^\'\\\n]|\\.)*\'?')
_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_-])(?:0[xX][0-9a-fA-F]+|\d+(?:\.\d+)?)(?![A-Za-z0-9_-])")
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

SCLT_PATTERNS = [
    ("number", _NUMBER_RE),
    ("cast", re.compile(rf"{_WB_L}(?:{_SCLT_BUILTINS})(?=\s*\()|{_WB_L}(?:Vec2|Vec3){_WB_R}")),
    (
        "keyword",
        re.compile(
            rf"{_WB_L}(?:abstract|func|trigger|if|elif|else|for|while|in|break|continue|return|"
            rf"and|or|not|print|input|true|false|take|const|stack){_WB_R}"
        ),
    ),
    (
        "directive",
        re.compile(
            rf"@[A-Za-z_][A-Za-z0-9_-]*|{_WB_L}(?:alloc|free|import|from|ALLOC|FREE){_WB_R}"
        ),
    ),
    ("string", _STRING_RE),
    ("comment", re.compile(r"(?://|#)[^\n]*")),
    ("task", _TASK_RE),
]

CPP_PATTERNS = [
    ("number", _NUMBER_RE),
    (
        "keyword",
        re.compile(
            r"\b(?:int|double|float|bool|void|auto|const|constexpr|return|if|else|while|for|"
            r"switch|case|break|continue|true|false|namespace|using|struct|class|"
            r"template|typename|static_cast|new|delete|nullptr|include)\b"
        ),
    ),
    ("directive", re.compile(r"^[ \t]*#\w+", re.M)),
    (
        "cast",
        re.compile(
            r"\bstd\b|\b(?:to_string|stoi|stod|cout|cin|endl|string|string_view|"
            r"vector|array|fstream|filesystem|Vec2|Vec3|"
            r"pow|sqrt|cbrt|hypot|exp|exp2|log|log10|log2|abs|fmod|ceil|floor|round|trunc|gcd|lcm|clamp|fma)\b"
        ),
    ),
    ("string", _STRING_RE),
    ("comment", re.compile(r"/\*[\s\S]*?\*/|//[^\n]*")),
    ("task", _TASK_RE),
]


class SyntaxHighlighter:
    """Перекрашивает буфер с дебаунсом 40 мс и поддерживает переключение темы."""

    def __init__(self, text: tk.Text, theme: str = "light") -> None:
        self.text = text
        self._theme = theme
        self._patterns = SCLT_PATTERNS
        self._job = None
        self.apply_theme(theme)

    def apply_theme(self, theme: str) -> None:
        self._theme = theme
        palette = SYNTAX_THEMES[theme]
        for tag, color in palette.items():
            self.text.tag_configure(tag, foreground=color)
        self.text.tag_raise("string")
        self.text.tag_raise("comment")
        self.text.tag_raise("task")

    def set_mode(self, mode: str) -> None:
        self._patterns = CPP_PATTERNS if mode == "cpp" else SCLT_PATTERNS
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
        for tag, pattern in self._patterns:
            for m in pattern.finditer(src):
                self.text.tag_add(tag, f"1.0+{m.start()}c", f"1.0+{m.end()}c")