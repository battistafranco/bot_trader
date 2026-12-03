"""Caché de precios diarios en la base."""
from __future__ import annotations

from collections.abc import Iterable

import pandas as pd
from sqlalchemy import delete, insert
from sqlmodel import Session, col, select

from app.core.errores import DatosInsuficientes

from .modelos import PrecioDiario, SerieDescargada, ahora_utc


class FaltanPrecios(DatosInsuficientes):
    """No hay precios guardados de algunos símbolos: hay que descargarlos."""

    def __init__(self, faltan: Iterable[str]):
        self.faltan = sorted(set(faltan))
        super().__init__(f"Faltan precios de: {', '.join(self.faltan)}. "
                         "Descargalos con POST /precios/descargar.")


def leer_series(s: Session, simbolos: Iterable[str]) -> dict[str, pd.Series]:
    """Cierres guardados por símbolo (índice de fechas). Omite los que no están."""
    simbolos = list(dict.fromkeys(simbolos))
    filas = s.exec(select(PrecioDiario.simbolo, PrecioDiario.fecha, PrecioDiario.cierre)
                   .where(col(PrecioDiario.simbolo).in_(simbolos))
                   .order_by(PrecioDiario.simbolo, PrecioDiario.fecha)).all()
    if not filas:
        return {}
    tabla = pd.DataFrame(filas, columns=["simbolo", "fecha", "cierre"])
    tabla["fecha"] = pd.to_datetime(tabla["fecha"]).astype("datetime64[ns]")
    series = {sim: grupo.set_index("fecha")["cierre"].rename(None).rename_axis(None)
              for sim, grupo in tabla.groupby("simbolo", sort=False)}
    return {sim: series[sim] for sim in simbolos if sim in series}


def requerir_series(s: Session, simbolos: Iterable[str]) -> dict[str, pd.Series]:
    """Como `leer_series`, pero lanza FaltanPrecios si falta alguno."""
    simbolos = list(dict.fromkeys(simbolos))
    series = leer_series(s, simbolos)
    faltan = [sim for sim in simbolos if sim not in series]
    if faltan:
        raise FaltanPrecios(faltan)
    return series


def guardar_serie(s: Session, simbolo: str, serie: pd.Series,
                  con_id: int | None = None) -> SerieDescargada:
    """Guarda una descarga. Los precios ajustados cambian con cada dividendo: la historia
    anterior a la descarga se reescala para empalmar; si no se puede, se descarta."""
    serie = serie.dropna().sort_index()
    serie.index = pd.to_datetime(serie.index)
    if serie.empty:
        raise DatosInsuficientes(f"La descarga de {simbolo} está vacía.")
    previa = leer_series(s, [simbolo]).get(simbolo)
    if previa is not None:
        anteriores = previa[previa.index < serie.index[0]]
        empalme = previa.get(serie.index[0])
        if not anteriores.empty and empalme:
            serie = pd.concat([anteriores * (serie.iloc[0] / empalme), serie])

    s.exec(delete(PrecioDiario).where(col(PrecioDiario.simbolo) == simbolo))
    s.exec(insert(PrecioDiario), params=[
        {"simbolo": simbolo, "fecha": t.date(), "cierre": float(v)} for t, v in serie.items()])
    resumen = s.get(SerieDescargada, simbolo) or SerieDescargada(
        simbolo=simbolo, desde=serie.index[0].date(), hasta=serie.index[-1].date(), dias=0)
    resumen.con_id = con_id if con_id is not None else resumen.con_id
    resumen.desde, resumen.hasta = serie.index[0].date(), serie.index[-1].date()
    resumen.dias, resumen.actualizado_en = len(serie), ahora_utc()
    s.add(resumen)
    s.commit()
    return resumen


def listar_series(s: Session) -> list[SerieDescargada]:
    return list(s.exec(select(SerieDescargada).order_by(SerieDescargada.simbolo)).all())


def ultimo_periodo(series: dict[str, pd.Series], anios: int = 1) -> dict[str, pd.Series]:
    """Recorta cada serie al último período, contado desde la fecha más reciente de todas
    (como pedir "1 Y" a IBKR)."""
    fin = max(v.index[-1] for v in series.values())
    corte = fin - pd.DateOffset(years=anios)
    return {sim: v[v.index > corte] for sim, v in series.items()}
