"""Copia de la cartera real a paper. Origen: `legacy/copiar_cartera.py`.

Exportar lee posiciones de la cuenta real (eso lo hace `app.ibkr` en solo lectura);
acá solo se decide qué se copia y qué órdenes harían falta en paper.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from .errores import CarteraVacia, TopeSuperado
from .rebalanceo import MARGEN, Orden, precio_limite, ventas_primero

MAXIMO_ORDEN = 200_000             # tope de seguridad por orden (USD)


@dataclass(frozen=True)
class Posicion:
    """Una posición tal como la informa IBKR."""
    simbolo: str
    con_id: int
    tipo: str            # secType: "STK", "OPT", "CASH"...
    moneda: str
    cantidad: float


@dataclass(frozen=True)
class FilaCartera:
    """Una fila de la cartera exportada (lo que antes era cartera.csv)."""
    simbolo: str
    con_id: int
    cantidad: float


@dataclass(frozen=True)
class ResultadoCopia:
    ordenes: list[Orden]
    # posiciones con fracciones: (símbolo, se copian, cantidad real)
    fracciones: list[tuple[str, int, float]] = field(default_factory=list)

    @property
    def total_compras(self) -> float:
        return sum(o.importe for o in self.ordenes if o.accion == "BUY")


def es_copiable(p: Posicion) -> bool:
    """Se copian acciones y ETFs en USD con posición larga."""
    return p.tipo == "STK" and p.moneda == "USD" and p.cantidad > 0


def exportar_cartera(posiciones: Iterable[Posicion]) -> tuple[list[FilaCartera], list[Posicion]]:
    """Devuelve (filas a copiar, posiciones no nulas que no se copian)."""
    filas, descartadas = [], []
    for p in posiciones:
        if es_copiable(p):
            filas.append(FilaCartera(p.simbolo, p.con_id, float(p.cantidad)))
        elif p.cantidad:
            descartadas.append(p)
    if not filas:
        raise CarteraVacia("No encontré acciones ni ETFs en USD para copiar.")
    return filas, descartadas


def agregar_espejo(filas: Iterable[FilaCartera],
                   posiciones_paper: Iterable[Posicion]) -> tuple[list[FilaCartera], list[str]]:
    """Modo espejo: lo copiable que está en paper y no en la cartera pasa a objetivo 0.

    Devuelve (filas con los agregados, símbolos agregados para vender).
    """
    filas = list(filas)
    en_cartera = {f.con_id for f in filas}
    agregados = []
    for p in posiciones_paper:
        if es_copiable(p) and p.con_id not in en_cartera:
            filas.append(FilaCartera(p.simbolo, p.con_id, 0.0))
            agregados.append(p.simbolo)
    return filas, agregados


def diferencias(filas: Iterable[FilaCartera],
                actuales: Mapping[int, float]) -> list[tuple[FilaCartera, int]]:
    """(fila, acciones a comprar o vender) para cada fila que no coincide con paper.
    Las fracciones no se copian: se toma la parte entera."""
    resultado = []
    for f in filas:
        diferencia = int(math.floor(f.cantidad) - actuales.get(f.con_id, 0))
        if diferencia:
            resultado.append((f, diferencia))
    return resultado


def con_ids_a_cotizar(filas: Iterable[FilaCartera], actuales: Mapping[int, float]) -> list[int]:
    """conId de los que hace falta precio (solo los que cambian)."""
    return [f.con_id for f, _ in diferencias(filas, actuales)]


def calcular_ordenes_copia(filas: Iterable[FilaCartera], actuales: Mapping[int, float],
                           precios: Mapping[int, float], *, margen: float = MARGEN,
                           maximo: float = MAXIMO_ORDEN) -> ResultadoCopia:
    """Órdenes para que paper (`actuales`, cantidades por conId) coincida con `filas`.

    `precios`: último precio por conId; basta con los de `con_ids_a_cotizar`.
    """
    filas = list(filas)
    fracciones = [(f.simbolo, math.floor(f.cantidad), f.cantidad)
                  for f in filas if math.floor(f.cantidad) != f.cantidad]
    ordenes = []
    for f, diferencia in diferencias(filas, actuales):
        compra = diferencia > 0
        orden = Orden("BUY" if compra else "SELL", f.simbolo, abs(diferencia),
                      precio_limite(precios[f.con_id], compra, margen), f.con_id)
        if orden.importe > maximo:
            raise TopeSuperado(f"La orden de {f.simbolo} supera el tope por orden.")
        ordenes.append(orden)
    return ResultadoCopia(ventas_primero(ordenes), fracciones)
