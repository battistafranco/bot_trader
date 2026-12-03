"""Pedidos de lectura a IBKR. Cada función recibe la `Sesion` de una conexión y corre en
su hilo (usar con `ConexionIBKR.ejecutar`). Ninguna envía órdenes."""
from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from app.core.controles import ANTIGUEDAD_MAX, validar_precio_vigente
from app.core.copia import Posicion
from app.core.errores import DatosInsuficientes

from .conexion import Sesion


def calificar(s: Sesion, *contratos):
    """Completa los contratos con los datos de IBKR; error si alguno no existe."""
    calificados = s.ib.qualifyContracts(*contratos)
    if len(calificados) != len(contratos):
        conocidos = {id(c) for c in calificados}
        faltan = [c.symbol or str(c.conId) for c in contratos if id(c) not in conocidos]
        raise DatosInsuficientes(f"IBKR no reconoce: {', '.join(faltan)}.")
    return list(contratos)


def cuentas(s: Sesion) -> list[str]:
    return list(s.ib.managedAccounts())


def posiciones(s: Sesion, cuenta: str) -> list[Posicion]:
    return [Posicion(p.contract.symbol, p.contract.conId, p.contract.secType,
                     p.contract.currency, float(p.position))
            for p in s.ib.positions(cuenta)]


def historia_diaria(s: Sesion, contrato, duracion: str = "1 Y") -> pd.Series:
    """Cierres diarios ajustados. Serie vacía si IBKR no devuelve nada."""
    barras = s.ib.reqHistoricalData(
        contrato, endDateTime="", durationStr=duracion, barSizeSetting="1 day",
        whatToShow="ADJUSTED_LAST", useRTH=True, timeout=120)
    return pd.Series([float(b.close) for b in barras],
                     index=pd.DatetimeIndex(pd.to_datetime([b.date for b in barras]),
                                            dtype="datetime64[ns]"), dtype=float)


def ultimo_precio(s: Sesion, contrato, antiguedad_max: float = ANTIGUEDAD_MAX) -> float:
    """Último precio de barras de 5 minutos; PrecioViejo si es más viejo de lo permitido."""
    barras = s.ib.reqHistoricalData(
        contrato, endDateTime="", durationStr="2 D", barSizeSetting="5 mins",
        whatToShow="TRADES", useRTH=True, formatDate=2)
    if not barras:
        raise DatosInsuficientes(f"Sin precio para {contrato.symbol}.")
    validar_precio_vigente(contrato.symbol, barras[-1].date, datetime.now(timezone.utc),
                           antiguedad_max)
    return float(barras[-1].close)


def ordenes_abiertas(s: Sesion) -> list[tuple[str, int]]:
    """(símbolo, conId) de cada orden abierta en la cuenta."""
    return [(t.contract.symbol, t.contract.conId) for t in s.ib.reqAllOpenOrders()]
