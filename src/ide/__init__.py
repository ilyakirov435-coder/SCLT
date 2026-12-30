"""Пакет GUI SCLT IDE: связующий модуль, окна и динамический экспорт языковых пакетов."""
from __future__ import annotations

import importlib
from pathlib import Path
import sys

__version__ = "0.1.0"

_SRC_DIR = Path(__file__).resolve().parent.parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from . import mine_ide
from .windows import analysis, editor, main_window, settings


def _export_lang_packages() -> list[str]:
    """Импортирует и экспортирует доступные языковые пакеты из langs/."""
    exported: list[str] = []
    langs_dir = _SRC_DIR / "langs"
    if not langs_dir.is_dir():
        return exported

    for entry in sorted(langs_dir.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir() or entry.name.startswith((".", "__")):
            continue
        pkg_name = entry.name
        try:
            mod = importlib.import_module(f"langs.{pkg_name}")
            globals()[pkg_name] = mod
            exported.append(pkg_name)
        except Exception:
            continue
    return exported


_LANG_EXPORTS = _export_lang_packages()

__all__ = [
    "mine_ide",
    "windows",
    "analysis",
    "editor",
    "main_window",
    "settings",
    *_LANG_EXPORTS,
]
