"""Backtest: tendencia (media de 200 días) vs cartera fija 2/3 vs comprar y mantener.

Origen: `legacy/backtest.py`. Señal al cierre de un día, ejecución al cierre siguiente.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .errores import DatosInsuficientes

SIMBOLOS: tuple[str, ...] = ("SPY", "QQQ", "IWM", "XLE", "XLV")
EFECTIVO = "BIL"        # ETF de letras del Tesoro: interés del efectivo
FRACCION = 2 / 3        # invertido en la cartera fija
VENTANA = 200           # días de la media móvil
COSTO = 0.001           # 0,10% por operación (comisión + slippage, supuesto)
HISTORIA_MINIMA = 500   # días de historia, además de la ventana, para sacar conclusiones
CORTE = 0.6             # el primer tramo es el 60% inicial de la curva

TENDENCIA = "Tendencia"
FIJA = "Fija 2/3"
COMPRAR_Y_MANTENER = "Comprar y mantener"


@dataclass(frozen=True)
class Tramo:
    nombre: str
    desde: pd.Timestamp
    hasta: pd.Timestamp
    tabla: pd.DataFrame          # filas: métricas; columnas: estrategias


@dataclass(frozen=True)
class ResultadoBacktest:
    curvas: dict[str, pd.Series]
    tramos: list[Tramo]


def simular(precios: pd.DataFrame, usar_filtro: bool, fraccion: float = 1.0,
            rebalancear: bool = False, *, simbolos: Sequence[str] = SIMBOLOS,
            efectivo: str = EFECTIVO, ventana: int = VENTANA,
            costo: float = COSTO) -> pd.Series:
    """Devuelve la curva de capital (empieza en el primer día con señal)."""
    rend_efectivo = precios[efectivo].pct_change().to_numpy()
    precios = precios[list(simbolos)]
    media = precios.rolling(ventana).mean()
    arriba = (precios > media).to_numpy()
    rend = precios.pct_change().to_numpy()
    meses = precios.index.to_period("M")
    n = len(precios.columns)

    inicio = ventana                       # primer día con señal del día anterior
    pesos = np.zeros(n)                    # lo no invertido rinde como el efectivo
    capital, curva = 1.0, []
    for i in range(inicio, len(precios)):
        # 1) resultado del día con las posiciones que ya se tenían
        total = 1 + np.dot(pesos, rend[i]) + (1 - pesos.sum()) * rend_efectivo[i]
        capital *= total
        pesos = pesos * (1 + rend[i]) / total
        # 2) al cierre: operar con la señal del cierre anterior
        primer_dia = i == inicio
        cambio_de_mes = meses[i] != meses[i - 1]
        if primer_dia or ((usar_filtro or rebalancear) and cambio_de_mes):
            activo = arriba[i - 1] if usar_filtro else np.ones(n, dtype=bool)
            objetivo = fraccion * activo / n
            capital *= 1 - costo * np.abs(objetivo - pesos).sum()
            pesos = objetivo
        curva.append(capital)
    return pd.Series(curva, index=precios.index[inicio:])


def metricas(curva: pd.Series, rend_efectivo: pd.Series) -> dict[str, float]:
    """Métricas de una curva. `rend_efectivo`: rendimientos diarios del efectivo."""
    base = curva / curva.iloc[0]
    anios = (base.index[-1] - base.index[0]).days / 365.25
    r = base.pct_change().dropna()
    exceso = r - rend_efectivo.reindex(r.index)   # Sharpe: lo ganado por encima del efectivo
    return {
        "Retorno anual %": (base.iloc[-1] ** (1 / anios) - 1) * 100,
        "Volatilidad %": r.std() * np.sqrt(252) * 100,
        "Peor caída %": (base / base.cummax() - 1).min() * 100,
        "Sharpe": exceso.mean() / exceso.std() * np.sqrt(252),
        "10.000 USD terminan en": 10_000 * base.iloc[-1],
    }


def preparar_precios(precios: pd.DataFrame, *, hoy: pd.Timestamp | str | None = None,
                     simbolos: Sequence[str] = SIMBOLOS, efectivo: str = EFECTIVO,
                     ventana: int = VENTANA,
                     historia_minima: int = HISTORIA_MINIMA) -> pd.DataFrame:
    """Valida los precios y saca la barra de hoy (todavía no cerró)."""
    faltan = [s for s in [*simbolos, efectivo] if s not in precios]
    if faltan:
        raise DatosInsuficientes(f"Faltan precios de: {', '.join(faltan)}.")
    hoy = pd.Timestamp.today() if hoy is None else pd.Timestamp(hoy)
    precios = precios[precios.index < hoy.normalize()]
    if len(precios) < ventana + historia_minima:
        raise DatosInsuficientes("Hay muy poca historia para sacar conclusiones.")
    return precios


def curvas_estrategias(precios: pd.DataFrame, *, simbolos: Sequence[str] = SIMBOLOS,
                       efectivo: str = EFECTIVO, fraccion: float = FRACCION,
                       ventana: int = VENTANA, costo: float = COSTO) -> dict[str, pd.Series]:
    kw = dict(simbolos=simbolos, efectivo=efectivo, ventana=ventana, costo=costo)
    return {TENDENCIA: simular(precios, True, **kw),
            FIJA: simular(precios, False, fraccion, rebalancear=True, **kw),
            COMPRAR_Y_MANTENER: simular(precios, False, **kw)}


def tablas_por_tramo(curvas: dict[str, pd.Series], rend_efectivo: pd.Series,
                     corte: float = CORTE) -> list[Tramo]:
    """Métricas de cada estrategia en todo el período, el primer 60% y el último 40%."""
    referencia = next(iter(curvas.values()))
    i = int(len(referencia) * corte)
    tramos = {"Todo": slice(None), "Primer 60%": slice(0, i), "Último 40%": slice(i, None)}
    resultado = []
    for nombre, tramo in tramos.items():
        fechas = referencia.iloc[tramo].index
        tabla = pd.DataFrame({k: metricas(v.iloc[tramo], rend_efectivo)
                              for k, v in curvas.items()})
        resultado.append(Tramo(nombre, fechas[0], fechas[-1], tabla))
    return resultado


def correr_backtest(precios: pd.DataFrame, *, hoy: pd.Timestamp | str | None = None,
                    simbolos: Sequence[str] = SIMBOLOS, efectivo: str = EFECTIVO,
                    fraccion: float = FRACCION, ventana: int = VENTANA,
                    costo: float = COSTO,
                    historia_minima: int = HISTORIA_MINIMA) -> ResultadoBacktest:
    """Todo el backtest de `legacy/backtest.py` a partir de precios diarios ajustados."""
    precios = preparar_precios(precios, hoy=hoy, simbolos=simbolos, efectivo=efectivo,
                               ventana=ventana, historia_minima=historia_minima)
    curvas = curvas_estrategias(precios, simbolos=simbolos, efectivo=efectivo,
                                fraccion=fraccion, ventana=ventana, costo=costo)
    rend_efectivo = precios[efectivo].pct_change()
    return ResultadoBacktest(curvas, tablas_por_tramo(curvas, rend_efectivo))
