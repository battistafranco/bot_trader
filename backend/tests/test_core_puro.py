"""`app.core` es lógica pura: sin print, input, SystemExit ni acceso a IBKR."""
import ast
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[1] / "app" / "core"
PROHIBIDOS = {"print", "input", "SystemExit", "exit", "quit", "open"}


@pytest.mark.parametrize("archivo", sorted(CORE.glob("*.py")), ids=lambda p: p.name)
def test_sin_efectos_ni_ibkr(archivo):
    arbol = ast.parse(archivo.read_text(encoding="utf-8"))
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Name):
            assert nodo.id not in PROHIBIDOS, f"{archivo.name}:{nodo.lineno} usa {nodo.id}"
        if isinstance(nodo, (ast.Import, ast.ImportFrom)):
            modulos = [a.name for a in nodo.names] + [getattr(nodo, "module", None) or ""]
            assert not any("ib_async" in m or "ibkr" in m for m in modulos), \
                f"{archivo.name}:{nodo.lineno} importa IBKR"
