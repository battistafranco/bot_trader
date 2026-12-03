"""Estado de las conexiones, cartera, caché de precios y tareas."""
from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete
from sqlmodel import Session

from app.core import copia
from app.core.errores import DatosInsuficientes
from app.db import precios as cache
from app.db.modelos import PosicionCartera, ahora_utc
from app.db.sesion import sesion
from app.ibkr import operaciones as op
from app.ibkr.conexion import Sesion
from app.orders.propuestas import cartera_guardada
from app.tareas import Tarea

from . import esquemas as e
from .contexto import Contexto, conexion, contexto, db

router = APIRouter()


# ---- estado ----

@router.get("/estado", response_model=e.EstadoSalida, tags=["estado"],
            summary="Estado de las conexiones con TWS (no intenta conectar)")
def estado(ctx: Contexto = Depends(contexto)):
    return {"conexiones": [asdict(c.comprobar()) for c in ctx.ibkr.conexiones.values()]}


@router.post("/conexiones/{nombre}/conectar", response_model=e.EstadoConexion,
             tags=["estado"], summary="Conectar o reconectar (paper o real)")
def conectar(nombre: str, ctx: Contexto = Depends(contexto)):
    return asdict(conexion(nombre, ctx).conectar())


@router.post("/conexiones/{nombre}/desconectar", response_model=e.EstadoConexion,
             tags=["estado"], summary="Cerrar la conexión")
def desconectar(nombre: str, ctx: Contexto = Depends(contexto)):
    c = conexion(nombre, ctx)
    c.desconectar()
    return asdict(c.estado)


# ---- cartera ----

def _cartera(filas: list[PosicionCartera]) -> dict:
    return {"exportada_en": filas[0].exportada_en if filas else None,
            "posiciones": [{"simbolo": f.simbolo, "con_id": f.con_id, "cantidad": f.cantidad}
                           for f in filas]}


@router.get("/cartera", response_model=e.CarteraSalida, tags=["cartera"],
            summary="Cartera exportada de la cuenta real")
def ver_cartera(s: Session = Depends(db)):
    return _cartera(cartera_guardada(s))


@router.post("/cartera/exportar", response_model=e.ExportacionSalida, tags=["cartera"],
             summary="Exportar la cartera de la cuenta real (solo lectura)")
def exportar_cartera(entrada: e.ExportarEntrada | None = None,
                     ctx: Contexto = Depends(contexto), s: Session = Depends(db)):
    """Lee las posiciones de la cuenta real por una conexión de solo lectura y reemplaza
    la cartera guardada. Se copian acciones y ETFs en USD con posición larga."""
    elegida = entrada.cuenta if entrada else None

    def leer(ses: Sesion):
        cuentas = op.cuentas(ses)
        if elegida is None and len(cuentas) != 1:
            raise DatosInsuficientes("Hay más de una cuenta: indicá cuál exportar.")
        cuenta = elegida or cuentas[0]
        if cuenta not in cuentas:
            raise DatosInsuficientes(f"La cuenta {cuenta} no está en esta conexión.")
        return op.posiciones(ses, cuenta)

    filas, descartadas = copia.exportar_cartera(ctx.ibkr.real.ejecutar(leer))
    momento = ahora_utc()
    s.exec(delete(PosicionCartera))
    nuevas = [PosicionCartera(simbolo=f.simbolo, con_id=f.con_id, cantidad=f.cantidad,
                              exportada_en=momento) for f in filas]
    s.add_all(nuevas)
    s.commit()
    return {**_cartera(nuevas),
            "descartadas": [{"simbolo": d.simbolo, "tipo": d.tipo, "moneda": d.moneda,
                             "cantidad": d.cantidad} for d in descartadas]}


# ---- precios ----

@router.get("/precios", response_model=list[e.SerieSalida], tags=["precios"],
            summary="Series guardadas en la caché")
def ver_precios(s: Session = Depends(db)):
    return [x.model_dump() for x in cache.listar_series(s)]


def _tarea(t: Tarea) -> dict:
    return {**{k: getattr(t, k) for k in ("id", "tipo", "estado", "total", "hechos",
                                         "actual", "error", "resultado", "creada_en",
                                         "terminada_en")}, "progreso": t.progreso}


@router.post("/precios/descargar", response_model=e.TareaSalida, status_code=202,
             tags=["precios"], summary="Descargar precios diarios (tarea en segundo plano)")
def descargar_precios(entrada: e.DescargaEntrada, ctx: Contexto = Depends(contexto),
                      s: Session = Depends(db)):
    """Descarga cierres diarios ajustados y los guarda en la caché. Devuelve una tarea;
    el progreso se consulta en GET /tareas/{id}."""
    con_ids = {p.simbolo: p.con_id for p in cartera_guardada(s)}
    simbolos = entrada.simbolos or [*con_ids, *ctx.config.referencias]
    simbolos = list(dict.fromkeys(x.strip().upper() for x in simbolos if x.strip()))
    if not simbolos:
        raise HTTPException(422, "No hay símbolos para descargar.")
    c = conexion(entrada.conexion, ctx)
    pausa, duracion = ctx.config.pausa_descargas, entrada.duracion

    def bajar(simbolo: str):
        def pedido(ses: Sesion):
            contrato = (ses.contrato(con_ids[simbolo]) if simbolo in con_ids
                        else ses.stock(simbolo))
            op.calificar(ses, contrato)
            serie = op.historia_diaria(ses, contrato, duracion)
            if pausa:
                ses.ib.sleep(pausa)            # respeta los límites de IBKR
            return serie, contrato.conId
        return c.ejecutar(pedido)

    def trabajo(tarea: Tarea) -> dict:
        guardados, sin_datos, errores = {}, [], {}
        with sesion(ctx.motor) as ses_db:
            for simbolo in simbolos:
                tarea.actual = simbolo
                try:
                    serie, con_id = bajar(simbolo)
                except DatosInsuficientes as error:
                    errores[simbolo] = str(error)
                else:
                    if serie.empty:
                        sin_datos.append(simbolo)
                    else:
                        guardados[simbolo] = cache.guardar_serie(ses_db, simbolo, serie,
                                                                 con_id).dias
                tarea.avanzar()
        return {"guardados": guardados, "sin_datos": sin_datos, "errores": errores}

    return _tarea(ctx.tareas.lanzar("descarga_precios", len(simbolos), trabajo))


# ---- tareas ----

@router.get("/tareas", response_model=list[e.TareaSalida], tags=["tareas"],
            summary="Tareas recientes")
def ver_tareas(ctx: Contexto = Depends(contexto)):
    return [_tarea(t) for t in ctx.tareas.listar()]


@router.get("/tareas/{id_}", response_model=e.TareaSalida, tags=["tareas"],
            summary="Progreso de una tarea", responses={404: {"model": e.Error}})
def ver_tarea(id_: str, ctx: Contexto = Depends(contexto)):
    t = ctx.tareas.obtener(id_)
    if t is None:
        raise HTTPException(404, "No existe esa tarea.")
    return _tarea(t)

