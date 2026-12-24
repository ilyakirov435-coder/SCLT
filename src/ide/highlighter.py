"""Подсветка синтаксиса ForgeQL (.fql/.iql/.ign) и C++ (.cpp) в палитрах Light и Dark."""
from __future__ import annotations

import re
import tkinter as tk

SYNTAX_THEMES = {
    "light": {
        "directive": "#c026d3",  # Мягкий маджента-фиолетовый (@ENV, CREATE, CALL, AF, AC...)
        "keyword": "#d946ef",    # Розово-фиолетовый для ключевых слов (def, if, for, return, true, false)
        "cast": "#3b82f6",       # Чистый голубой для встроенных функций, arg(), range(), типов
        "string": "#6366f1",     # Мягкий индиго для строковых литералов
        "number": "#d97706",     # Тёплый янтарный для чисел
        "comment": "#9ca3af",    # Приглушённый серый для комментариев //
        "task": "#ea580c",       # Оранжевый акцент для [AI_TASK] и [MEMORY_RULE]
    },
    "dark": {
        "directive": "#e879f9",  # Пастельный орхидейно-фиолетовый
        "keyword": "#f472b6",    # Нежно-розовый для ключевых слов
        "cast": "#60a5fa",       # Мягкий небесно-голубой для встроенных функций и типов
        "string": "#818cf8",     # Пастельный индиго для строк
        "number": "#f59e0b",     # Тёплый золотисто-янтарный для чисел
        "comment": "#6b7280",    # Спокойный серый для комментариев
        "task": "#fb923c",       # Мягкий персиково-оранжевый для [AI_TASK]
    },
}

COLORS = SYNTAX_THEMES["light"]

_STRING_RE = re.compile(r'"(?:[^"\\\n]|\\.)*"?')
_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_-])\d+(?:\.\d+)?(?![A-Za-z0-9_-])")
_TASK_RE = re.compile(r"\[(?:AI_TASK|MEMORY_RULE):[^\n]*")

_WB_L = r"(?<![A-Za-z0-9_-])"
_WB_R = r"(?![A-Za-z0-9_-])"

_FQL_BUILTINS = (
    "str|int|float|double|bool|arg|range|print|input|"
    "pow|sqrt|cbrt|hypot|exp|exp2|log|log10|log2|"
    "abs|fmod|ceil|floor|round|trunc|gcd|lcm|clamp|fma"
)

FQL_PATTERNS = [
    ("number", _NUMBER_RE),
    ("cast", re.compile(rf"{_WB_L}(?:{_FQL_BUILTINS})(?=\s*\()")),
    ("keyword", re.compile(rf"{_WB_L}(?:def|fn|if|elif|else|for|while|in|break|continue|return|print|input|true|false|take){_WB_R}")),
    ("directive", re.compile(rf"@ENV{_WB_R}|{_WB_L}(?:CREATE|CALL|STOP|AF|AC|ALLOC|FREE|LANG|ALLOW|DENY|import){_WB_R}")),
    ("string", _STRING_RE),
    ("comment", re.compile(r"//[^\n]*")),
    ("task", _TASK_RE),
]

IGN_PATTERNS = FQL_PATTERNS

CPP_PATTERNS = [
    ("number", _NUMBER_RE),
    ("keyword", re.compile(
        r"\b(?:int|double|float|bool|void|auto|const|return|if|else|while|for|"
        r"switch|case|break|continue|true|false|namespace|using|struct|class|"
        r"template|typename|static_cast|new|delete|nullptr|include)\b"
    )),
    ("directive", re.compile(r"^[ \t]*#\w+", re.M)),
    ("cast", re.compile(
        r"\bstd\b|\b(?:to_string|stoi|stod|cout|cin|endl|string|Vec2|"
        r"pow|sqrt|cbrt|hypot|exp|exp2|log|log10|log2|abs|fmod|ceil|floor|round|trunc|gcd|lcm|clamp|fma)\b"
    )),
    ("string", _STRING_RE),
    ("comment", re.compile(r"/\*[\s\S]*?\*/|//[^\n]*")),
    ("task", _TASK_RE),
]


class SyntaxHighlighter:
    """Перекрашивает буфер с дебаунсом 40 мс и поддерживает переключение темы."""

    def __init__(self, text: tk.Text, theme: str = "light") -> None:
        self.text = text
        self._theme = theme
        self._patterns = FQL_PATTERNS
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
        self._patterns = CPP_PATTERNS if mode == "cpp" else FQL_PATTERNS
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
