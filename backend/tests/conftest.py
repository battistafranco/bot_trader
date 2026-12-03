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


# ---- API con clientes simulados ----

PUERTO_PAPER, PUERTO_REAL = 7497, 7496
CUENTA_PAPER, CUENTA_REAL = "DU1234567", "U7654321"


class EntornoApi:
    def __init__(self, cliente, paper, real, contexto):
        self.cliente, self.paper, self.real, self.contexto = cliente, paper, real, contexto

    def esperar_tarea(self, respuesta, timeout: float = 30):
        assert respuesta.status_code == 202, respuesta.text
        id_ = respuesta.json()["id"]
        self.contexto.tareas.esperar(id_, timeout)
        return self.cliente.get(f"/tareas/{id_}").json()


@pytest.fixture
def api(tmp_path):
    from fastapi.testclient import TestClient

    from app.api.main import crear_app
    from app.config import Config

    paper = fake.FakeIB(cuentas=[CUENTA_PAPER])
    real = fake.FakeIB(cuentas=[CUENTA_REAL])
    config = Config(db_url=f"sqlite:///{(tmp_path / 'prueba.db').as_posix()}",
                    puerto_paper=PUERTO_PAPER, puerto_real=PUERTO_REAL,
                    pausa_descargas=0, timeout_pedido=20, timeout_conexion=1)
    app = crear_app(config, fake.api_simulada({PUERTO_PAPER: paper, PUERTO_REAL: real}))
    with TestClient(app) as cliente:
        yield EntornoApi(cliente, paper, real, app.state.contexto)
    # ningún test de la API envía órdenes
    assert paper.enviadas == [] and real.enviadas == []
