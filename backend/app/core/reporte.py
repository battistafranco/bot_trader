"""Reporte de la cartera: concentración, peso vs riesgo y comparación con referencias.

Origen: `legacy/reporte.py`. Devuelve porcentajes, no montos.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .errores import CarteraVacia, DatosInsuficientes

REFERENCIAS: tuple[str, ...] = ("SPY", "VT", "QQQ")
MINIMO_DIAS = 200      # menos historia que esto: queda fuera del cálculo histórico


@dataclass(frozen=True)
class Concentracion:
    posiciones: int
    top5: float                 # fracción (0 a 1) que suman las 5 más grandes
    numero_efectivo: float      # 1 / suma de pesos al cuadrado


@dataclass(frozen=True)
class ResultadoReporte:
    peso: pd.Series             # fracción por símbolo, de mayor a menor
    concentracion: Concentracion
    cortas: list[str]           # posiciones con poca historia, fuera del cálculo histórico
    peso_cortas: float
    desde: pd.Timestamp
    hasta: pd.Timestamp
    tabla: pd.DataFrame         # filas: métricas; columnas: "Tu cartera" y referencias
    detalle: pd.DataFrame       # por posición: "Peso %", "Riesgo %", "Correl. QQQ"


def resumen(r: pd.Series, spy: pd.Series) -> dict[str, float]:
    """Métricas de una serie de rendimientos diarios."""
    curva = pd.concat([pd.Series([1.0]), (1 + r).cumprod()])
    return {"Retorno %": (curva.iloc[-1] - 1) * 100,
            "Volatilidad %": r.std() * np.sqrt(252) * 100,
            "Peor caída %": (curva / curva.cummax() - 1).min() * 100,
            "Beta vs SPY": r.cov(spy) / spy.var()}


def pesos(cantidades: Mapping[str, float], ultimos: Mapping[str, float]) -> pd.Series:
    """Peso de cada posición según su valor de mercado, de mayor a menor."""
    valor = pd.Series({s: cantidades[s] * ultimos[s] for s in ultimos})
    return (valor / valor.sum()).sort_values(ascending=False)


def concentracion(peso: pd.Series) -> Concentracion:
    return Concentracion(len(peso), float(peso.head(5).sum()), float(1 / (peso ** 2).sum()))


def contribucion_riesgo(rend: pd.DataFrame, w: pd.Series) -> pd.Series:
    """Parte de las variaciones de la cartera `rend @ w` que aporta cada columna (suma 100)."""
    r = rend @ w
    return pd.Series({s: w[s] * rend[s].cov(r) / r.var() * 100 for s in rend})


def generar_reporte(precios: Mapping[str, pd.Series], cantidades: Mapping[str, float],
                    referencias: Mapping[str, pd.Series], *,
                    minimo_dias: int = MINIMO_DIAS) -> ResultadoReporte:
    """`precios` y `referencias`: cierres diarios ajustados por símbolo (incluir SPY y QQQ).
    `cantidades`: acciones por símbolo de la cartera."""
    if not precios:
        raise CarteraVacia("La cartera está vacía.")
    for falta in {"SPY", "QQQ"} - set(referencias):
        raise DatosInsuficientes(f"Falta la referencia {falta}.")
    vacias = [s for s, v in {**precios, **referencias}.items() if v.empty]
    if vacias:
        raise DatosInsuficientes(f"Sin datos para {', '.join(vacias)}.")

    peso = pesos(cantidades, {s: v.iloc[-1] for s, v in precios.items()})
    largas = [s for s in peso.index if len(precios[s]) >= minimo_dias]
    cortas = [s for s in peso.index if s not in largas]
    if not largas:
        raise DatosInsuficientes("Ninguna posición tiene historia suficiente.")

    todo = pd.DataFrame({**{s: precios[s] for s in largas},
                         **{"ref_" + s: v for s, v in referencias.items()}}).dropna()
    rend = todo.pct_change().dropna()
    w = peso[largas] / peso[largas].sum()
    cartera = rend[largas] @ w                 # supone los pesos de hoy fijos todo el período
    spy = rend["ref_SPY"]

    tabla = pd.DataFrame({"Tu cartera": resumen(cartera, spy),
                          **{s: resumen(rend["ref_" + s], spy) for s in referencias}})
    detalle = pd.DataFrame({
        "Peso %": peso * 100,
        "Riesgo %": contribucion_riesgo(rend[largas], w),
        "Correl. QQQ": pd.Series({s: rend[s].corr(rend["ref_QQQ"]) for s in largas}),
    }).loc[peso.index]
    return ResultadoReporte(peso, concentracion(peso), cortas, float(peso[cortas].sum()),
                            rend.index[0], rend.index[-1], tabla, detalle)
