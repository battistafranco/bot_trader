"""Cliente IBKR simulado para tests. Nunca abre conexiones de red.

Imita la parte de la API de `ib_async` que usa la app (mismos nombres de métodos y
atributos), sin depender de `ib_async`:

    ib = FakeIB(cuentas=["DU123"])
    ib.agregar("SPY", con_id=756733, ultimo=500.0, diarios=serie_de_cierres)
    ib.fijar_posicion("DU123", "SPY", 10)
    ib.connect("127.0.0.1", 7497, clientId=1, readonly=True)

Ejecución de órdenes, configurable por símbolo con `ib.ejecucion[simbolo]`:
    "llenar"   (por defecto) se ejecuta completa al precio límite.
    "viva"     queda abierta (Submitted) hasta que se cancele.
    "parcial"  se ejecuta la mitad (redondeo hacia abajo) y el resto queda abierto.
    "rechazar" IBKR la cancela sin ejecutar nada.

En una conexión `readonly=True`, `placeOrder` lanza `OrdenEnSoloLectura`, igual que TWS
rechaza órdenes de una API en solo lectura.

Para probar la conexión: `ib.disponible = False` hace que `connect` falle como con TWS
cerrado, y `ib.cortar()` simula que se cae la conexión. `api_simulada` arma el
`ApiIBKR` que usa `app.ibkr.conexion` con un FakeIB por puerto.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import pandas as pd

TERMINADOS = {"Filled", "Cancelled", "ApiCancelled", "Inactive"}


class OrdenEnSoloLectura(RuntimeError):
    """Se intentó enviar una orden por una conexión de solo lectura."""


class NoConectado(ConnectionError):
    """Se usó el cliente sin conectar."""


# --- Estructuras con los mismos nombres de atributos que ib_async ---------------------

@dataclass
class Contract:
    secType: str = ""
    conId: int = 0
    symbol: str = ""
    exchange: str = ""
    currency: str = ""


def Stock(symbol: str = "", exchange: str = "", currency: str = "") -> Contract:  # noqa: N802
    return Contract(secType="STK", symbol=symbol, exchange=exchange, currency=currency)


@dataclass
class Order:
    action: str = ""
    totalQuantity: float = 0.0
    orderType: str = ""
    lmtPrice: float = 0.0
    account: str = ""
    tif: str = ""
    orderId: int = 0


def LimitOrder(action: str, totalQuantity: float, lmtPrice: float,  # noqa: N802, N803
               **kwargs) -> Order:
    return Order(action=action, totalQuantity=totalQuantity, orderType="LMT",
                 lmtPrice=lmtPrice, **kwargs)


@dataclass
class BarData:
    date: date | datetime
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


@dataclass
class Position:
    account: str
    contract: Contract
    position: float
    avgCost: float = 0.0


@dataclass
class OrderStatus:
    status: str = "PendingSubmit"
    filled: float = 0.0
    remaining: float = 0.0
    avgFillPrice: float = 0.0


@dataclass
class Trade:
    contract: Contract
    order: Order
    orderStatus: OrderStatus = field(default_factory=OrderStatus)

    def isDone(self) -> bool:  # noqa: N802
        return self.orderStatus.status in TERMINADOS

    def isActive(self) -> bool:  # noqa: N802
        return not self.isDone()


# --- Cliente simulado ------------------------------------------------------------------

@dataclass
class Instrumento:
    simbolo: str
    con_id: int
    tipo: str = "STK"
    moneda: str = "USD"
    ultimo: float | None = None             # último precio intradiario
    diarios: pd.Series | None = None        # cierres diarios ajustados, índice de fechas

    def contrato(self) -> Contract:
        return Contract(secType=self.tipo, conId=self.con_id, symbol=self.simbolo,
                        exchange="SMART", currency=self.moneda)


class FakeIB:
    """Sustituto de `ib_async.IB` con precios, posiciones, cuentas y órdenes en memoria."""

    def __init__(self, cuentas: list[str] | tuple[str, ...] = ("DU1234567",), *,
                 ahora=None, antiguedad_minutos: float = 5.0):
        self.cuentas = list(cuentas)
        self.instrumentos: dict[str, Instrumento] = {}
        self.posiciones: dict[str, dict[int, float]] = {c: {} for c in self.cuentas}
        self.ejecucion: dict[str, str] = {}
        self.trades: list[Trade] = []           # todas las órdenes, incluidas las previas
        self.enviadas: list[Trade] = []         # solo las enviadas con placeOrder
        self.conexiones: list[dict] = []        # historial de connect()
        self.ahora = ahora or (lambda: datetime.now(timezone.utc))
        self.antiguedad_minutos = antiguedad_minutos   # de la última barra intradiaria
        self.conectado = False
        self.readonly = True
        self.disponible = True                  # False: TWS cerrado
        self._ids = itertools.count(1)
        self._con_ids = itertools.count(900_001)

    # ---- configuración para los tests ----

    def agregar(self, simbolo: str, *, con_id: int | None = None, tipo: str = "STK",
                moneda: str = "USD", ultimo: float | None = None,
                diarios: pd.Series | None = None) -> Instrumento:
        if ultimo is None and diarios is not None and not diarios.empty:
            ultimo = float(diarios.iloc[-1])
        inst = Instrumento(simbolo, con_id or next(self._con_ids), tipo, moneda, ultimo,
                           diarios)
        self.instrumentos[simbolo] = inst
        return inst

    def fijar_posicion(self, cuenta: str, simbolo: str, cantidad: float) -> None:
        self.posiciones.setdefault(cuenta, {})[self.instrumentos[simbolo].con_id] = cantidad

    def agregar_orden_abierta(self, simbolo: str, accion: str = "BUY",
                              cantidad: float = 1, limite: float = 1.0) -> Trade:
        """Una orden que ya estaba abierta antes (por ejemplo, puesta a mano en TWS)."""
        orden = LimitOrder(accion, cantidad, limite, orderId=next(self._ids))
        trade = Trade(self.instrumentos[simbolo].contrato(), orden,
                      OrderStatus("Submitted", 0.0, cantidad))
        self.trades.append(trade)
        return trade

    # ---- conexión ----

    def connect(self, host: str = "127.0.0.1", port: int = 7497, clientId: int = 1,  # noqa: N803
                timeout: float = 4, readonly: bool = False, account: str = "", **_):
        if self.conectado:
            raise ConnectionError("Ya está conectado.")
        if not self.disponible:
            raise ConnectionRefusedError(f"Nada escucha en {host}:{port}.")
        self.conexiones.append({"host": host, "port": port, "clientId": clientId,
                                "readonly": readonly})
        self.conectado, self.readonly = True, readonly
        return self

    def disconnect(self) -> None:
        self.conectado = False

    def cortar(self) -> None:
        """Simula que TWS cortó la conexión."""
        self.conectado = False

    def isConnected(self) -> bool:  # noqa: N802
        return self.conectado

    def sleep(self, secs: float = 0.02) -> bool:
        self._requiere_conexion()
        return True

    def _requiere_conexion(self) -> None:
        if not self.conectado:
            raise NoConectado("El cliente simulado no está conectado.")



    # ---- cuentas y posiciones ----

    def managedAccounts(self) -> list[str]:  # noqa: N802
        self._requiere_conexion()
        return list(self.cuentas)

    def positions(self, account: str = "") -> list[Position]:
        self._requiere_conexion()
        por_con_id = {i.con_id: i for i in self.instrumentos.values()}
        return [Position(cuenta, por_con_id[c].contrato(), float(q))
                for cuenta, pos in self.posiciones.items()
                if not account or cuenta == account
                for c, q in pos.items() if q]

    # ---- contratos y precios ----

    def _buscar(self, contrato: Contract) -> Instrumento | None:
        for inst in self.instrumentos.values():
            if (contrato.conId and inst.con_id == contrato.conId) or \
                    (not contrato.conId and inst.simbolo == contrato.symbol):
                return inst
        return None

    def qualifyContracts(self, *contracts: Contract) -> list[Contract]:  # noqa: N802
        self._requiere_conexion()
        calificados = []
        for c in contracts:
            inst = self._buscar(c)
            if inst is None:
                continue                     # ib_async también omite los desconocidos
            c.conId, c.symbol, c.secType, c.currency = (inst.con_id, inst.simbolo,
                                                        inst.tipo, inst.moneda)
            c.exchange = c.exchange or "SMART"
            calificados.append(c)
        return calificados

    def reqHistoricalData(self, contract: Contract, endDateTime="", durationStr="1 D",  # noqa: N802, N803
                          barSizeSetting="1 day", whatToShow="TRADES", useRTH=True,  # noqa: N803
                          formatDate=1, keepUpToDate=False, chartOptions=None,  # noqa: N803
                          timeout=60) -> list[BarData]:
        self._requiere_conexion()
        inst = self._buscar(contract)
        if inst is None:
            return []
        if barSizeSetting.endswith(("day", "days", "week", "month")):
            return self._diarios(inst, durationStr)
        return self._intradiarios(inst)

    def _diarios(self, inst: Instrumento, duracion: str) -> list[BarData]:
        if inst.diarios is None or inst.diarios.empty:
            return []
        serie = inst.diarios.dropna()
        n, unidad = duracion.split()
        n = int(n)
        delta = {"S": pd.Timedelta(seconds=n), "D": pd.Timedelta(days=n),
                 "W": pd.Timedelta(weeks=n), "M": pd.DateOffset(months=n),
                 "Y": pd.DateOffset(years=n)}[unidad]
        serie = serie[serie.index > serie.index[-1] - delta]
        return [BarData(t.date(), v, v, v, v) for t, v in serie.items()]

    def _intradiarios(self, inst: Instrumento) -> list[BarData]:
        if inst.ultimo is None:
            return []
        fin = self.ahora() - timedelta(minutes=self.antiguedad_minutos)
        return [BarData(fin - timedelta(minutes=5 * (2 - k)), inst.ultimo, inst.ultimo,
                        inst.ultimo, inst.ultimo) for k in range(3)]

    # ---- órdenes ----

    def reqAllOpenOrders(self) -> list[Trade]:  # noqa: N802
        self._requiere_conexion()
        return [t for t in self.trades if not t.isDone()]

    def openTrades(self) -> list[Trade]:  # noqa: N802
        return self.reqAllOpenOrders()

    def placeOrder(self, contract: Contract, order: Order) -> Trade:  # noqa: N802
        self._requiere_conexion()
        if self.readonly:
            raise OrdenEnSoloLectura("Conexión de solo lectura: no se pueden enviar órdenes.")
        inst = self._buscar(contract)
        if inst is None:
            raise ValueError(f"Contrato desconocido: {contract}")
        order.orderId = order.orderId or next(self._ids)
        cantidad = order.totalQuantity
        modo = self.ejecucion.get(inst.simbolo, "llenar")
        estado = {"llenar": OrderStatus("Filled", cantidad, 0.0, order.lmtPrice),
                  "viva": OrderStatus("Submitted", 0.0, cantidad),
                  "parcial": OrderStatus("Submitted", cantidad // 2,
                                         cantidad - cantidad // 2, order.lmtPrice),
                  "rechazar": OrderStatus("Cancelled", 0.0, cantidad)}[modo]
        trade = Trade(contract, order, estado)
        self.trades.append(trade)
        self.enviadas.append(trade)
        self._mover_posicion(order, inst, estado.filled)
        return trade

    def cancelOrder(self, order: Order) -> Trade | None:  # noqa: N802
        self._requiere_conexion()
        for t in self.trades:
            if t.order.orderId == order.orderId and not t.isDone():
                t.orderStatus.status = "Cancelled"
                return t
        return None

    def _mover_posicion(self, order: Order, inst: Instrumento, cantidad: float) -> None:
        if not cantidad:
            return
        cuenta = order.account or self.cuentas[0]
        signo = 1 if order.action == "BUY" else -1
        pos = self.posiciones.setdefault(cuenta, {})
        pos[inst.con_id] = pos.get(inst.con_id, 0) + signo * cantidad


def api_simulada(clientes: dict[int, FakeIB]):
    """`ApiIBKR` que entrega el FakeIB de cada puerto. Puerto sin cliente: TWS cerrado."""
    from .conexion import ApiIBKR

    def crear(puerto: int) -> FakeIB:
        if puerto not in clientes:
            cerrado = FakeIB()
            cerrado.disponible = False
            return cerrado
        return clientes[puerto]

    return ApiIBKR(crear, Stock, Contract, LimitOrder)
