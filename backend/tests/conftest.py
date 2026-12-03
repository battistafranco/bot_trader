"""Fixtures comunes.

- Ningún test puede conectar con el `ib_async` real (red de seguridad autouse).
- `legacy` importa los scripts originales de `legacy/` con un `ib_async` falso que
  entrega un `FakeIB`, y redirige todos sus archivos a una carpeta temporal.
"""
from __future__ import annotations

import importlib
import sys
import types
from pathlib import Path

import pytest

from app.ibkr import fake

LEGACY = Path(__file__).resolve().parents[2] / "legacy"
MODULOS_LEGACY = ("backtest", "bot_paper", "copiar_cartera", "reporte", "simulador")


@pytest.fixture(autouse=True)
def sin_ibkr_real(monkeypatch):
    """Si `ib_async` está instalado, sus conexiones fallan durante los tests."""
    try:
        import ib_async
    except ImportError:
        return

    def prohibido(*_a, **_k):
        raise RuntimeError("Los tests no se conectan a IBKR: usá app.ibkr.fake.FakeIB.")

    for metodo in ("connect", "connectAsync"):
        monkeypatch.setattr(ib_async.IB, metodo, prohibido)


class Legacy:
    """Acceso a los scripts originales, aislados en `carpeta`."""

    def __init__(self, monkeypatch, carpeta: Path):
        self.monkeypatch = monkeypatch
        self.carpeta = carpeta
        self.ib = fake.FakeIB()

    def cargar(self, nombre: str) -> types.ModuleType:
        modulo = importlib.import_module(nombre)
        assert Path(modulo.__file__).parent == LEGACY
        # todos los archivos (cartera.csv, ordenes.csv, STOP, reporte.csv...) van a tmp
        for m in MODULOS_LEGACY:
            cargado = sys.modules.get(m)
            if cargado is None:
                continue
            for attr, valor in (("CARPETA", self.carpeta),
                                ("ARCHIVO", self.carpeta / "cartera.csv"),
                                ("PRECIOS", self.carpeta / "precios_cartera.csv")):
                if hasattr(cargado, attr):
                    self.monkeypatch.setattr(cargado, attr, valor)
        return modulo

    def correr(self, funcion, argv: list[str], respuesta: str | None = None):
        """Corre `funcion` (un main) con esos argumentos; `respuesta` para input()."""
        self.monkeypatch.setattr(sys, "argv", argv)
        if respuesta is not None:
            self.monkeypatch.setattr("builtins.input", lambda *_: respuesta)
        return funcion()


@pytest.fixture
def legacy(monkeypatch, tmp_path):
    stub = types.ModuleType("ib_async")
    entorno = Legacy(monkeypatch, tmp_path)
    stub.IB = lambda: entorno.ib
    stub.Stock, stub.Contract, stub.LimitOrder = fake.Stock, fake.Contract, fake.LimitOrder
    monkeypatch.setitem(sys.modules, "ib_async", stub)
    monkeypatch.syspath_prepend(str(LEGACY))
    monkeypatch.setattr(sys, "dont_write_bytecode", True)   # legacy/ queda intacto
    monkeypatch.chdir(tmp_path)                               # backtest.py usa el cwd
    for m in MODULOS_LEGACY:
        sys.modules.pop(m, None)
    yield entorno
    for m in MODULOS_LEGACY:
        sys.modules.pop(m, None)
