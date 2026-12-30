from __future__ import annotations

from pathlib import Path
import threading
from typing import Callable

from .simulation.sim_exec import SimExecMixin
from .simulation.sim_expr import SimExprMixin
from .simulation.sim_models import (
    PROGRAM_DIR,
    SimAbstractDef,
    SimFuncDef,
    SimScope,
    SimTriggerDef,
    SimulationError,
    SimulationStopped,
    normalize_lang,
)


def _default_output(text: str) -> None:
    print(text, end="", flush=True)


def _default_input(prompt: str) -> str:
    return input(prompt)


class DSLSimulator(SimExprMixin, SimExecMixin):
    """Интерактивный интерпретатор-симулятор SCLT DSL."""

    def __init__(
        self,
        lang: str = "eng",
        output_fn: Callable[[str], None] | None = None,
        input_fn: Callable[[str], str] | None = None,
        stop_event: threading.Event | None = None,
        max_loop_steps: int = 100_000,
        max_recursion_depth: int = 128,
        extension_dir: Path | None = None,
    ) -> None:
        self.lang = normalize_lang(lang)
        self._out = output_fn or _default_output
        self._in = input_fn or _default_input
        self._stop_event = stop_event
        self.MAX_LOOP_ITERATIONS = max_loop_steps
        self.MAX_RECURSION_DEPTH = max_recursion_depth
        self.extension_dir = extension_dir or (PROGRAM_DIR / "extension")

        self.global_scope = SimScope()
        self.funcs: dict[str, SimFuncDef] = {}
        self.triggers: dict[str, SimTriggerDef] = {}
        self.abstracts: dict[str, SimAbstractDef] = {}
        self.imported_modules: set[str] = set()
        self._call_depth = 0
        self._loop_depth = 0

    def _emit_line(self, text: str) -> None:
        self._check_stopped()
        self._out(f">> {text}\n")

    def _ask_input(self, prompt: str, line: int = 0) -> str:
        self._check_stopped()
        try:
            val = self._in(prompt)
        except EOFError as exc:
            if self._stop_event is not None and self._stop_event.is_set():
                raise SimulationStopped("Simulation stopped by user") from exc
            raise SimulationError(f"Line {line}: Input stream closed.", line=line) from exc
        self._check_stopped()
        return val

    def _check_stopped(self) -> None:
        if self._stop_event is not None and self._stop_event.is_set():
            raise SimulationStopped("Simulation stopped by user")

    def run(self, source_code: str) -> None:
        self.global_scope = SimScope()
        self.funcs = {}
        self.triggers = {}
        self.abstracts = {}
        self.imported_modules = set()
        self._call_depth = 0
        self._loop_depth = 0

        indexed_lines = list(enumerate(source_code.splitlines(), start=1))
        exec_lines = self._prescan_definitions(indexed_lines, top_level=True)
        self._exec_block(exec_lines, self.global_scope, in_trigger=False)
        self._verify_scope_freed(self.global_scope, "main", is_main=True)


def simulate_dsl(
    source_code: str,
    lang: str = "eng",
    output_fn: Callable[[str], None] | None = None,
    input_fn: Callable[[str], str] | None = None,
    stop_event: threading.Event | None = None,
    max_loop_steps: int = 100_000,
    max_recursion_depth: int = 128,
    extension_dir: Path | None = None,
) -> None:
    sim = DSLSimulator(
        lang=lang,
        output_fn=output_fn,
        input_fn=input_fn,
        stop_event=stop_event,
        max_loop_steps=max_loop_steps,
        max_recursion_depth=max_recursion_depth,
        extension_dir=extension_dir,
    )
    sim.run(source_code)


__all__ = [
    "DSLSimulator",
    "SimulationError",
    "SimulationStopped",
    "simulate_dsl",
]