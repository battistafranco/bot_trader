"""Rebalanceo de la cartera fija 2/3. Origen: `legacy/bot_paper.py`.

Solo calcula órdenes propuestas; enviarlas es trabajo de `app.orders`.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from .errores import TopeSuperado

CAPITAL = 100_000                     # USD que administra el bot
OBJETIVO: dict[str, float] = {"SPY": 2 / 15, "QQQ": 2 / 15, "IWM": 2 / 15,
                              "XLE": 2 / 15, "XLV": 2 / 15, "BIL": 1 / 3}
MINIMO = 100                          # no operar diferencias menores (USD)
FRACCION_MAXIMA = 0.40                # tope por orden, como fracción del capital
MARGEN = 0.002                        # precio límite: 0,2% peor que el último


@dataclass(frozen=True)
class Orden:
    accion: str          # "BUY" o "SELL"
    simbolo: str
    cantidad: int
    limite: float
    con_id: int | None = None

    @property
    def importe(self) -> float:
        return self.cantidad * self.limite


def precio_limite(precio: float, compra: bool, margen: float = MARGEN) -> float:
    """Precio límite un `margen` peor que el último, redondeado a centavos."""
    return round(precio * (1 + margen if compra else 1 - margen), 2)


def ventas_primero(ordenes: Iterable[Orden]) -> list[Orden]:
    return sorted(ordenes, key=lambda o: o.accion != "SELL")


def calcular_ordenes(posiciones: Mapping[str, float], precios: Mapping[str, float], *,
                     objetivo: Mapping[str, float] = OBJETIVO, capital: float = CAPITAL,
                     minimo: float = MINIMO, maximo: float | None = None,
                     margen: float = MARGEN) -> list[Orden]:
    """Órdenes para llevar `posiciones` (cantidades por símbolo) al `objetivo`.

    `maximo`: tope por orden en USD; por defecto el 40% del capital.
    """
    if maximo is None:
        maximo = FRACCION_MAXIMA * capital
    ordenes = []
    for simbolo, peso in objetivo.items():
        precio = precios[simbolo]
        deseadas = math.floor(capital * peso / precio)
        diferencia = deseadas - int(posiciones.get(simbolo, 0))
        if abs(diferencia) * precio < minimo:
            continue
        compra = diferencia > 0
        orden = Orden("BUY" if compra else "SELL", simbolo, abs(diferencia),
                      precio_limite(precio, compra, margen))
        if orden.importe > maximo:
            raise TopeSuperado(f"La orden de {simbolo} supera el tope. Revisá la cuenta.")
        ordenes.append(orden)
    return ventas_primero(ordenes)
