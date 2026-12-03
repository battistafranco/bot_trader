"""Propuestas de órdenes: rebalanceo y copia/espejo.

Una propuesta tiene id, vence a los pocos minutos y es de un solo uso. Acá solo se calculan
y guardan; confirmarlas y enviarlas a paper es la fase 4.
"""
from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import asdict
from datetime import datetime, timedelta

from sqlmodel import Session, select

from app.core import copia, rebalanceo
from app.core.controles import con_ordenes_abiertas, cuenta_paper_unica
from app.core.errores import CarteraVacia
from app.core.rebalanceo import Orden
from app.db.modelos import PosicionCartera, Propuesta, ahora_utc
from app.ibkr import operaciones as op
from app.ibkr.conexion import ConexionIBKR, Sesion

PENDIENTE, USADA, CANCELADA, VENCIDA = "pendiente", "usada", "cancelada", "vencida"


def estado_efectivo(p: Propuesta, ahora: datetime | None = None) -> str:
    """Una propuesta pendiente cuyo plazo pasó se informa como vencida."""
    if p.estado == PENDIENTE and p.vence_en <= (ahora or ahora_utc()):
        return VENCIDA
    return p.estado


def guardar(s: Session, tipo: str, cuenta: str, ordenes: list[Orden], *,
            vigencia_min: float, parametros: Mapping | None = None,
            avisos: list[str] | None = None) -> Propuesta:
    creada = ahora_utc()
    p = Propuesta(id=str(uuid.uuid4()), tipo=tipo, cuenta=cuenta, creada_en=creada,
                  vence_en=creada + timedelta(minutes=vigencia_min),
                  ordenes=[asdict(o) for o in ordenes], parametros=dict(parametros or {}),
                  avisos=list(avisos or []))
    s.add(p)
    s.commit()
    return p


def obtener(s: Session, id_: str) -> Propuesta | None:
    return s.get(Propuesta, id_)


def listar(s: Session, limite: int = 50) -> list[Propuesta]:
    return list(s.exec(select(Propuesta).order_by(Propuesta.creada_en.desc())
                       .limit(limite)).all())


def _aviso_abiertas(abiertas: set) -> list[str]:
    if not abiertas:
        return []
    return [f"Ya hay órdenes abiertas en {', '.join(sorted(map(str, abiertas)))}: "
            "no se podrá enviar hasta resolverlas en TWS."]


def proponer_rebalanceo(conexion: ConexionIBKR, s: Session, *, vigencia_min: float,
                        antiguedad_max: float, capital: float,
                        objetivo: Mapping[str, float] = rebalanceo.OBJETIVO,
                        minimo: float = rebalanceo.MINIMO, maximo: float | None = None,
                        margen: float = rebalanceo.MARGEN) -> Propuesta:
    """Órdenes para llevar la cuenta paper a la cartera fija `objetivo`."""
    def leer(ses: Sesion):
        cuenta = cuenta_paper_unica(op.cuentas(ses))
        contratos = dict(zip(objetivo, op.calificar(ses, *(ses.stock(x) for x in objetivo))))
        precios = {x: op.ultimo_precio(ses, c, antiguedad_max) for x, c in contratos.items()}
        tenencias = {p.simbolo: p.cantidad for p in op.posiciones(ses, cuenta)
                     if p.tipo == "STK"}
        abiertas = {sim for sim, _ in op.ordenes_abiertas(ses)}
        return cuenta, precios, tenencias, abiertas

    cuenta, precios, tenencias, abiertas = conexion.ejecutar(leer)
    ordenes = rebalanceo.calcular_ordenes(tenencias, precios, objetivo=objetivo,
                                          capital=capital, minimo=minimo, maximo=maximo,
                                          margen=margen)
    parametros = {"capital": capital, "objetivo": dict(objetivo), "minimo": minimo,
                  "maximo": maximo if maximo is not None
                  else rebalanceo.FRACCION_MAXIMA * capital,
                  "margen": margen, "precios": precios}
    avisos = _aviso_abiertas(con_ordenes_abiertas(abiertas, objetivo))
    return guardar(s, "rebalanceo", cuenta, ordenes, vigencia_min=vigencia_min,
                   parametros=parametros, avisos=avisos)


def cartera_guardada(s: Session) -> list[PosicionCartera]:
    return list(s.exec(select(PosicionCartera).order_by(PosicionCartera.id)).all())


def proponer_copia(conexion: ConexionIBKR, s: Session, *, espejo: bool, vigencia_min: float,
                   antiguedad_max: float, margen: float = rebalanceo.MARGEN,
                   maximo: float = copia.MAXIMO_ORDEN) -> Propuesta:
    """Órdenes para que paper coincida con la cartera exportada de la cuenta real.
    Con `espejo`, además vende en paper lo que no está en la cartera."""
    filas = [copia.FilaCartera(p.simbolo, p.con_id, p.cantidad) for p in cartera_guardada(s)]
    if not filas:
        raise CarteraVacia("No hay cartera exportada: primero POST /cartera/exportar.")

    def leer(ses: Sesion):
        cuenta = cuenta_paper_unica(op.cuentas(ses))
        en_paper = op.posiciones(ses, cuenta)
        objetivo, agregados = (copia.agregar_espejo(filas, en_paper) if espejo
                               else (filas, []))
        actuales = {p.con_id: p.cantidad for p in en_paper}
        pedir = copia.con_ids_a_cotizar(objetivo, actuales)
        contratos = op.calificar(ses, *(ses.contrato(c) for c in pedir))
        precios = {c.conId: op.ultimo_precio(ses, c, antiguedad_max) for c in contratos}
        abiertas = {con_id for _, con_id in op.ordenes_abiertas(ses)}
        return cuenta, objetivo, agregados, actuales, precios, abiertas

    cuenta, objetivo, agregados, actuales, precios, abiertas = conexion.ejecutar(leer)
    resultado = copia.calcular_ordenes_copia(objetivo, actuales, precios, margen=margen,
                                             maximo=maximo)
    avisos = [f"{x} no está en la cartera: se vende (espejo)." for x in agregados]
    avisos += [f"{x}: se copian {d} de {r} (sin fracciones)."
               for x, d, r in resultado.fracciones]
    simbolos = {f.con_id: f.simbolo for f in objetivo}
    avisos += _aviso_abiertas({simbolos[c] for c in
                               con_ordenes_abiertas(abiertas, [o.con_id for o in
                                                               resultado.ordenes])})
    parametros = {"espejo": espejo, "margen": margen, "maximo": maximo,
                  "total_compras": resultado.total_compras,
                  "precios": {simbolos[c]: v for c, v in precios.items()}}
    return guardar(s, "espejo" if espejo else "copia", cuenta, resultado.ordenes,
                   vigencia_min=vigencia_min, parametros=parametros, avisos=avisos)
