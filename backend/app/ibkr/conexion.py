"""Conexión única por puerto con TWS / IB Gateway, con pedidos serializados.

Cada `ConexionIBKR` tiene un hilo propio con su event loop (ib_async lo necesita) y
todos los pedidos pasan por ese hilo, uno por vez. Si la conexión se cae, el próximo
pedido reconecta.

Seguridad (regla 2): los puertos de cuenta real se abren siempre con readonly=True, y
una conexión que no es de solo lectura se cierra si la cuenta no es paper.
"""
from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as TimeoutFuturo
from dataclasses import dataclass, field
from typing import Any, TypeVar

from app.config import HOST, PUERTOS_REALES
from app.core.controles import es_cuenta_paper
from app.core.errores import CuentaNoPaper

T = TypeVar("T")


class ErrorIBKR(Exception):
    """No se pudo hablar con TWS / IB Gateway."""


@dataclass(frozen=True)
class ApiIBKR:
    """Lo que hace falta de `ib_async`: crear el cliente y armar contratos."""
    crear_ib: Callable[[int], Any]        # puerto -> cliente IB
    Stock: Callable[..., Any]
    Contract: Callable[..., Any]
    LimitOrder: Callable[..., Any]


def api_real() -> ApiIBKR:
    import ib_async

    return ApiIBKR(lambda _puerto: ib_async.IB(), ib_async.Stock, ib_async.Contract,
                   ib_async.LimitOrder)


@dataclass
class Sesion:
    """Lo que recibe cada pedido: el cliente conectado y cómo armar contratos."""
    ib: Any
    api: ApiIBKR

    def stock(self, simbolo: str):
        return self.api.Stock(simbolo, "SMART", "USD")

    def contrato(self, con_id: int):
        return self.api.Contract(conId=con_id, exchange="SMART")


@dataclass
class Estado:
    nombre: str
    puerto: int
    client_id: int
    readonly: bool
    conectado: bool = False
    tipo: str = "desconocido"          # paper, real o desconocido (sin conectar)
    cuentas: list[str] = field(default_factory=list)
    error: str | None = None


def _nuevo_loop() -> None:
    asyncio.set_event_loop(asyncio.new_event_loop())


class ConexionIBKR:
    def __init__(self, api: ApiIBKR, nombre: str, puerto: int, client_id: int, *,
                 readonly: bool = True, timeout_conexion: float = 10.0,
                 timeout_pedido: float = 180.0):
        if puerto in PUERTOS_REALES and not readonly:
            raise CuentaNoPaper(f"El puerto {puerto} es de cuenta real: solo lectura.")
        self.api = api
        self.estado = Estado(nombre, puerto, client_id, readonly)
        self.timeout_conexion = timeout_conexion
        self.timeout_pedido = timeout_pedido
        self._ib = None
        self._hilo = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"ibkr-{nombre}",
                                        initializer=_nuevo_loop)
        self._cerrada = threading.Event()

    # ---- dentro del hilo de la conexión ----

    def _conectar(self) -> None:
        e = self.estado
        if self._ib is None:
            self._ib = self.api.crear_ib(e.puerto)
        if self._ib.isConnected():
            return
        try:
            self._ib.connect(HOST, e.puerto, clientId=e.client_id, readonly=e.readonly,
                             timeout=self.timeout_conexion)
            cuentas = list(self._ib.managedAccounts())
        except Exception as error:      # noqa: BLE001  ib_async lanza tipos variados
            self._marcar_caida(f"No se pudo conectar a TWS en el puerto {e.puerto}: {error}")
            raise ErrorIBKR(e.error) from error
        paper = bool(cuentas) and all(es_cuenta_paper(c) for c in cuentas)
        if not paper and not e.readonly:
            self._ib.disconnect()
            self._marcar_caida("La cuenta no es paper: se cerró la conexión.")
            raise CuentaNoPaper(e.error)
        e.conectado, e.cuentas, e.error = True, cuentas, None
        e.tipo = "paper" if paper else "real"

    def _marcar_caida(self, error: str | None) -> None:
        self.estado.conectado, self.estado.error = False, error

    def _correr(self, pedido: Callable[[Sesion], T], reintentar: bool) -> T:
        intentos = 2 if reintentar else 1
        for intento in range(intentos):
            self._conectar()
            try:
                return pedido(Sesion(self._ib, self.api))
            except (ConnectionError, OSError) as error:
                self._marcar_caida(f"Se cortó la conexión: {error}")
                if self._ib is not None and self._ib.isConnected():
                    self._ib.disconnect()
                if intento == intentos - 1:
                    raise ErrorIBKR(self.estado.error) from error
        raise AssertionError("inalcanzable")

    # ---- desde cualquier hilo ----

    def ejecutar(self, pedido: Callable[[Sesion], T], *, reintentar: bool = True,
                 timeout: float | None = None) -> T:
        """Corre `pedido(sesion)` en el hilo de la conexión y espera el resultado.

        `reintentar`: si se cae la conexión, reconecta y lo repite una vez. Usar
        `reintentar=False` para pedidos que no se pueden repetir (órdenes)."""
        if self._cerrada.is_set():
            raise ErrorIBKR("La conexión está cerrada.")
        return self._esperar(self._hilo.submit(self._correr, pedido, reintentar),
                             timeout or self.timeout_pedido)

    @staticmethod
    def _esperar(futuro, timeout: float):
        try:
            return futuro.result(timeout=timeout)
        except TimeoutFuturo as error:
            raise ErrorIBKR("IBKR tardó demasiado en responder.") from error

    @property
    def _margen(self) -> float:
        """Espera para tareas internas: puede haber un pedido largo delante en la cola."""
        return self.timeout_pedido * 2 + 5

    def conectar(self) -> Estado:
        """Conecta (o reconecta) y devuelve el estado."""
        self.ejecutar(lambda _s: None, reintentar=False)
        return self.estado

    def comprobar(self) -> Estado:
        """Actualiza `conectado` sin intentar conectar."""
        def mirar():
            if self._ib is not None and not self._ib.isConnected():
                self._marcar_caida(self.estado.error)
        self._esperar(self._hilo.submit(mirar), self._margen)
        return self.estado

    def desconectar(self) -> None:
        def cortar():
            if self._ib is not None and self._ib.isConnected():
                self._ib.disconnect()
            self._marcar_caida(None)
        self._esperar(self._hilo.submit(cortar), self._margen)

    def cerrar(self) -> None:
        if not self._cerrada.is_set():
            self.desconectar()
            self._cerrada.set()
            self._hilo.shutdown(wait=True)


class GestorIBKR:
    """Una conexión por puerto: "paper" y "real"."""

    def __init__(self, api: ApiIBKR, *, puerto_paper: int, puerto_real: int,
                 client_id_paper: int, client_id_real: int,
                 timeout_conexion: float = 10.0, timeout_pedido: float = 180.0):
        if puerto_paper in PUERTOS_REALES:
            raise CuentaNoPaper(f"El puerto {puerto_paper} es de cuenta real, no paper.")
        if puerto_paper == puerto_real:
            raise ValueError("Los puertos paper y real tienen que ser distintos.")
        kw = dict(timeout_conexion=timeout_conexion, timeout_pedido=timeout_pedido)
        # en la fase 1 nada envía órdenes: también paper es de solo lectura
        self.conexiones = {
            "paper": ConexionIBKR(api, "paper", puerto_paper, client_id_paper,
                                  readonly=True, **kw),
            "real": ConexionIBKR(api, "real", puerto_real, client_id_real,
                                 readonly=True, **kw),
        }

    @property
    def paper(self) -> ConexionIBKR:
        return self.conexiones["paper"]

    @property
    def real(self) -> ConexionIBKR:
        return self.conexiones["real"]

    def cerrar(self) -> None:
        for c in self.conexiones.values():
            c.cerrar()
