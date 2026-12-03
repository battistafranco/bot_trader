"""Controles de seguridad puros, tomados de `legacy/bot_paper.py` y `legacy/copiar_cartera.py`.

Solo deciden; no conectan ni envían nada.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime

from .errores import CuentaNoPaper, PrecioViejo

ANTIGUEDAD_MAX = 30   # minutos; evita operar con mercado cerrado


def es_cuenta_paper(cuenta: str) -> bool:
    """Las cuentas paper de IBKR empiezan con D."""
    return cuenta.startswith("D")


def cuenta_paper_unica(cuentas: Sequence[str]) -> str:
    """Devuelve la cuenta si hay exactamente una y es paper; si no, CuentaNoPaper."""
    if len(cuentas) != 1 or not es_cuenta_paper(cuentas[0]):
        raise CuentaNoPaper("Esto no parece una única cuenta paper.")
    return cuentas[0]


def minutos_desde(momento: datetime, ahora: datetime) -> float:
    return (ahora - momento).total_seconds() / 60


def validar_precio_vigente(simbolo: str, momento: datetime, ahora: datetime,
                           antiguedad_max: float = ANTIGUEDAD_MAX) -> None:
    """`momento`: hora de la última barra (con zona horaria, igual que `ahora`)."""
    if minutos_desde(momento, ahora) > antiguedad_max:
        raise PrecioViejo(f"Precio viejo de {simbolo}: ¿mercado cerrado?")


def con_ordenes_abiertas(abiertas: Iterable, pedidas: Iterable) -> set:
    """Identificadores (símbolos o conId) que ya tienen órdenes abiertas."""
    return set(abiertas) & set(pedidas)


def seguir_tras_fallo(accion: str, orden_viva: bool) -> bool:
    """Tras una orden no completada: una compra fallida deja seguir con las demás;
    una venta fallida o una orden que sigue viva frena todo."""
    return accion != "SELL" and not orden_viva
