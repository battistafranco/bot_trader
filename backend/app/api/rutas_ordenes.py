"""Propuestas de órdenes e historial. Nada de esto envía órdenes (eso es la fase 4)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session, select

from app.core import rebalanceo as rb
from app.db.modelos import OrdenRegistrada, Propuesta
from app.orders import propuestas as pr

from . import esquemas as e
from .contexto import Contexto, contexto, db

router = APIRouter()
ERRORES = {409: {"model": e.Error, "description": "La cuenta no es paper o el precio "
                                                  "es viejo (¿mercado cerrado?)."},
           422: {"model": e.Error, "description": "Tope por orden superado o datos "
                                                  "insuficientes."},
           503: {"model": e.Error, "description": "No se pudo hablar con TWS."}}


def _propuesta(p: Propuesta) -> dict:
    return {**p.model_dump(exclude={"ordenes"}), "estado": pr.estado_efectivo(p),
            "ordenes": [{**o, "importe": o["cantidad"] * o["limite"]} for o in p.ordenes]}


@router.post("/propuestas/rebalanceo", response_model=e.PropuestaSalida, status_code=201,
             tags=["propuestas"], summary="Proponer el rebalanceo de la cuenta paper",
             responses=ERRORES)
def proponer_rebalanceo(entrada: e.RebalanceoEntrada | None = None,
                        ctx: Contexto = Depends(contexto), s: Session = Depends(db)):
    """Calcula las órdenes para llevar la cuenta paper a la cartera objetivo, con precios
    de los últimos minutos. Devuelve una propuesta que vence; no envía nada."""
    entrada = entrada or e.RebalanceoEntrada()
    c = ctx.config
    p = pr.proponer_rebalanceo(
        ctx.ibkr.paper, s, vigencia_min=c.vigencia_propuesta_min,
        antiguedad_max=c.antiguedad_max_min, capital=entrada.capital or c.capital,
        objetivo={k.upper(): v for k, v in (entrada.objetivo or rb.OBJETIVO).items()},
        minimo=entrada.minimo, maximo=entrada.maximo, margen=entrada.margen)
    return _propuesta(p)


@router.post("/propuestas/copia", response_model=e.PropuestaSalida, status_code=201,
             tags=["propuestas"], summary="Proponer copiar la cartera real en paper",
             responses=ERRORES)
def proponer_copia(entrada: e.CopiaEntrada | None = None, ctx: Contexto = Depends(contexto),
                   s: Session = Depends(db)):
    """Órdenes para que paper coincida con la cartera exportada. Con `espejo`, además
    vende lo que está en paper y no en la cartera. No envía nada."""
    entrada = entrada or e.CopiaEntrada()
    c = ctx.config
    p = pr.proponer_copia(ctx.ibkr.paper, s, espejo=entrada.espejo,
                          vigencia_min=c.vigencia_propuesta_min,
                          antiguedad_max=c.antiguedad_max_min)
    return _propuesta(p)


@router.get("/propuestas", response_model=list[e.PropuestaSalida], tags=["propuestas"],
            summary="Propuestas recientes")
def ver_propuestas(limite: int = Query(50, ge=1, le=500), s: Session = Depends(db)):
    return [_propuesta(p) for p in pr.listar(s, limite)]


@router.get("/propuestas/{id_}", response_model=e.PropuestaSalida, tags=["propuestas"],
            summary="Una propuesta", responses={404: {"model": e.Error}})
def ver_propuesta(id_: str, s: Session = Depends(db)):
    p = pr.obtener(s, id_)
    if p is None:
        raise HTTPException(404, "No existe esa propuesta.")
    return _propuesta(p)


@router.get("/ordenes", response_model=list[e.OrdenRegistradaSalida], tags=["órdenes"],
            summary="Historial de órdenes enviadas")
def historial(limite: int = Query(100, ge=1, le=1000), s: Session = Depends(db)):
    filas = s.exec(select(OrdenRegistrada).order_by(OrdenRegistrada.fecha.desc(),
                                                    OrdenRegistrada.id.desc())
                   .limit(limite)).all()
    return [f.model_dump() for f in filas]
