"""Tablas de la base. Las horas son UTC con zona horaria (UTCDateTime de SQLModel).

En la fase 2 cartera, propuestas y órdenes pasan a pertenecer a un usuario.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel


def ahora_utc() -> datetime:
    return datetime.now(timezone.utc)


class PrecioDiario(SQLModel, table=True):
    """Cierre diario ajustado (ADJUSTED_LAST) de un símbolo."""
    __tablename__ = "precio_diario"
    simbolo: str = Field(primary_key=True, max_length=32)
    fecha: date = Field(primary_key=True)
    cierre: float


class SerieDescargada(SQLModel, table=True):
    """Resumen de lo que hay en caché por símbolo."""
    __tablename__ = "serie_descargada"
    simbolo: str = Field(primary_key=True, max_length=32)
    con_id: int | None = None
    desde: date
    hasta: date
    dias: int
    actualizado_en: datetime = Field(default_factory=ahora_utc)


class PosicionCartera(SQLModel, table=True):
    """Cartera exportada de la cuenta real (lo que antes era cartera.csv)."""
    __tablename__ = "posicion_cartera"
    id: int | None = Field(default=None, primary_key=True)
    simbolo: str = Field(max_length=32)
    con_id: int = Field(index=True)
    cantidad: float
    exportada_en: datetime = Field(default_factory=ahora_utc)


class Propuesta(SQLModel, table=True):
    """Órdenes propuestas. Se confirman y envían en la pantalla de Órdenes (fase 4)."""
    __tablename__ = "propuesta"
    id: str = Field(primary_key=True, max_length=36)
    tipo: str = Field(max_length=16)                    # rebalanceo, copia, espejo
    estado: str = Field(default="pendiente", max_length=16)   # pendiente, usada, cancelada
    cuenta: str = Field(max_length=32)
    creada_en: datetime = Field(default_factory=ahora_utc)
    vence_en: datetime
    ordenes: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    parametros: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    avisos: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))


class OrdenRegistrada(SQLModel, table=True):
    """Registro de cada orden enviada (lo que antes era ordenes.csv). Se llena en la fase 4."""
    __tablename__ = "orden_registrada"
    id: int | None = Field(default=None, primary_key=True)
    propuesta_id: str | None = Field(default=None, foreign_key="propuesta.id", index=True)
    fecha: datetime = Field(default_factory=ahora_utc, index=True)
    cuenta: str = Field(max_length=32)
    accion: str = Field(max_length=4)
    simbolo: str = Field(max_length=32)
    con_id: int | None = None
    cantidad: float
    limite: float
    estado: str = Field(max_length=32)
    ejecutadas: float = 0.0
    precio_medio: float = 0.0
