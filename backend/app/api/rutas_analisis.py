"""Reporte, simulación y backtest. Usan solo la caché de precios: no conectan con IBKR."""
from __future__ import annotations

import pandas as pd
from fastapi import APIRouter, Depends
from sqlmodel import Session

from app.core import backtest as bt
from app.core.errores import CarteraVacia
from app.core.reporte import generar_reporte
from app.core.simulador import simular_cartera
from app.db import precios as cache
from app.orders.propuestas import cartera_guardada

from . import esquemas as e
from .contexto import Contexto, contexto, db

router = APIRouter()
ERRORES = {409: {"model": e.Error, "description": "Faltan precios en la caché."},
           422: {"model": e.Error, "description": "Datos insuficientes o pedido inválido."}}


def _cartera_y_precios(s: Session, referencias: tuple[str, ...]):
    """Cantidades de la cartera y el último año de precios de cartera y referencias."""
    filas = cartera_guardada(s)
    if not filas:
        raise CarteraVacia("No hay cartera exportada: primero POST /cartera/exportar.")
    cantidades: dict[str, float] = {}
    for f in filas:
        cantidades[f.simbolo] = cantidades.get(f.simbolo, 0.0) + f.cantidad
    series = cache.requerir_series(s, [*cantidades, *referencias])
    return cantidades, cache.ultimo_periodo(series, anios=1)


@router.get("/reporte", response_model=e.ReporteSalida, tags=["análisis"],
            summary="Concentración, peso vs riesgo y comparación con las referencias",
            responses=ERRORES)
def reporte(ctx: Contexto = Depends(contexto), s: Session = Depends(db)):
    """Último año de la cartera exportada, con los pesos de hoy fijos todo el período."""
    refs = ctx.config.referencias
    cantidades, series = _cartera_y_precios(s, refs)
    r = generar_reporte({x: series[x] for x in cantidades}, cantidades,
                        {x: series[x] for x in refs})
    detalle = r.detalle
    return {
        "desde": r.desde.date(), "hasta": r.hasta.date(),
        "posiciones": r.concentracion.posiciones,
        "top5_pct": r.concentracion.top5 * 100,
        "numero_efectivo": r.concentracion.numero_efectivo,
        "cortas": r.cortas, "peso_cortas_pct": r.peso_cortas * 100,
        "tabla": e.tabla(r.tabla),
        "detalle": [{"simbolo": x, "peso_pct": e.numero(f["Peso %"]),
                     "riesgo_pct": e.numero(f["Riesgo %"]),
                     "correl_qqq": e.numero(f["Correl. QQQ"])} for x, f in detalle.iterrows()],
    }


@router.post("/simulacion", response_model=e.SimulacionSalida, tags=["análisis"],
             summary='"Qué pasaría si" cambiando pesos', responses=ERRORES)
def simulacion(entrada: e.SimulacionEntrada, ctx: Contexto = Depends(contexto),
               s: Session = Depends(db)):
    """Compara la cartera actual con la simulada en el último año. `EFECTIVO` rinde 0%;
    las referencias se pueden usar aunque no estén en la cartera."""
    cantidades, series = _cartera_y_precios(s, ctx.config.referencias)
    precios = pd.DataFrame(series).sort_index()
    if entrada.cambios is not None:
        r = simular_cartera(precios, cantidades, entrada.cambios)
    else:
        fijos = {k.upper(): v / 100 for k, v in (entrada.pesos or {}).items()}
        destino = entrada.destino.upper() if entrada.destino else None
        r = simular_cartera(precios, cantidades, fijos=fijos, destino=destino)
    return {
        "desde": r.desde.date(), "hasta": r.hasta.date(), "excluidas": r.excluidas,
        "tabla": e.tabla(r.tabla), "cambiaron": r.cambiaron,
        "detalle": [{"simbolo": x, "peso_actual_pct": f["Peso actual %"],
                     "peso_nuevo_pct": f["Peso nuevo %"],
                     "riesgo_actual_pct": e.numero(f["Riesgo actual %"]),
                     "riesgo_nuevo_pct": e.numero(f["Riesgo nuevo %"])}
                    for x, f in r.detalle.iterrows()],
    }


@router.post("/backtest", response_model=e.BacktestSalida, tags=["análisis"],
             summary="Tendencia vs cartera fija vs comprar y mantener", responses=ERRORES)
def backtest(entrada: e.BacktestEntrada, s: Session = Depends(db)):
    """Usa toda la historia guardada (para 15 años, descargá con duración "15 Y")."""
    simbolos = [x.upper() for x in entrada.simbolos]
    efectivo = entrada.efectivo.upper()
    precios = pd.DataFrame(cache.requerir_series(s, [*simbolos, efectivo])).dropna()
    r = bt.correr_backtest(precios, hoy=entrada.hoy, simbolos=simbolos, efectivo=efectivo,
                           fraccion=entrada.fraccion, ventana=entrada.ventana,
                           costo=entrada.costo)
    referencia = next(iter(r.curvas.values()))
    return {
        "fechas": [t.date() for t in referencia.index],
        "curvas": {k: v.tolist() for k, v in r.curvas.items()},
        "tramos": [{"nombre": t.nombre, "desde": t.desde.date(), "hasta": t.hasta.date(),
                    "tabla": e.tabla(t.tabla)} for t in r.tramos],
    }
