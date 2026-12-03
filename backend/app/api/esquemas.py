"""Esquemas de entrada y salida de la API (aparecen en la documentación OpenAPI)."""
from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any, Literal

import pandas as pd
from pydantic import BaseModel, Field, model_validator

from app.core import backtest as bt
from app.core import rebalanceo as rb

Tabla = dict[str, dict[str, float | None]]
"""Tabla de métricas: {columna: {fila: valor}}. Los valores sin dato van como null."""


def numero(v: Any) -> float | None:
    v = float(v)
    return None if math.isnan(v) or math.isinf(v) else v


def tabla(df: pd.DataFrame) -> Tabla:
    return {str(c): {str(f): numero(v) for f, v in df[c].items()} for c in df.columns}


# ---- conexión y estado ----

class EstadoConexion(BaseModel):
    nombre: Literal["paper", "real"]
    puerto: int
    client_id: int
    readonly: bool
    conectado: bool
    tipo: Literal["paper", "real", "desconocido"]
    cuentas: list[str]
    error: str | None = None


class EstadoSalida(BaseModel):
    conexiones: list[EstadoConexion]


# ---- cartera ----

class ExportarEntrada(BaseModel):
    cuenta: str | None = Field(None, description="Cuenta real a exportar, si hay más de una.")


class PosicionSalida(BaseModel):
    simbolo: str
    con_id: int
    cantidad: float


class CarteraSalida(BaseModel):
    exportada_en: datetime | None
    posiciones: list[PosicionSalida]


class Descartada(BaseModel):
    simbolo: str
    tipo: str
    moneda: str
    cantidad: float


class ExportacionSalida(CarteraSalida):
    descartadas: list[Descartada] = Field(
        description="Posiciones que no se copian (no son acciones/ETFs en USD o son cortas).")


# ---- precios y tareas ----

class SerieSalida(BaseModel):
    simbolo: str
    con_id: int | None
    desde: date
    hasta: date
    dias: int
    actualizado_en: datetime


class DescargaEntrada(BaseModel):
    simbolos: list[str] | None = Field(
        None, description="Por defecto: la cartera exportada y las referencias.")
    duracion: str = Field("1 Y", pattern=r"^[1-9]\d{0,2} [DWMY]$",
                          description='Como en IBKR: "1 Y", "15 Y", "6 M"...')
    conexion: Literal["paper", "real"] = "paper"


class TareaSalida(BaseModel):
    id: str
    tipo: str
    estado: Literal["pendiente", "corriendo", "completada", "fallida"]
    total: int
    hechos: int
    progreso: float = Field(description="De 0 a 1.")
    actual: str | None
    error: str | None
    resultado: dict[str, Any]
    creada_en: datetime
    terminada_en: datetime | None


# ---- reporte ----

class FilaReporte(BaseModel):
    simbolo: str
    peso_pct: float
    riesgo_pct: float | None = Field(description="Null si tiene poca historia.")
    correl_qqq: float | None


class ReporteSalida(BaseModel):
    desde: date
    hasta: date
    posiciones: int
    top5_pct: float
    numero_efectivo: float
    cortas: list[str] = Field(description="Fuera del cálculo histórico por poca historia.")
    peso_cortas_pct: float
    tabla: Tabla = Field(description='Columnas: "Tu cartera" y cada referencia.')
    detalle: list[FilaReporte]


# ---- simulación ----

class SimulacionEntrada(BaseModel):
    cambios: list[str] | None = Field(
        None, examples=[["NVDA=6", "VT=resto"]],
        description='Como en la línea de comandos: "NVDA=6", "VT=resto", "EFECTIVO=resto".')
    pesos: dict[str, float] | None = Field(
        None, examples=[{"NVDA": 6}], description="Pesos fijos en % (0 a 100).")
    destino: str | None = Field(None, description="Recibe la diferencia (con `pesos`).")

    @model_validator(mode="after")
    def _una_forma(self):
        if (self.cambios is None) == (self.pesos is None):
            raise ValueError("Mandá `cambios` o `pesos` (uno de los dos).")
        if self.destino and self.pesos is None:
            raise ValueError("`destino` va con `pesos`.")
        return self


class FilaSimulacion(BaseModel):
    simbolo: str
    peso_actual_pct: float
    peso_nuevo_pct: float
    riesgo_actual_pct: float | None
    riesgo_nuevo_pct: float | None


class SimulacionSalida(BaseModel):
    desde: date
    hasta: date
    excluidas: list[str]
    tabla: Tabla = Field(description='Columnas: "Actual", "Simulada", "Diferencia".')
    detalle: list[FilaSimulacion]
    cambiaron: list[str]


# ---- backtest ----

class BacktestEntrada(BaseModel):
    simbolos: list[str] = Field(default_factory=lambda: list(bt.SIMBOLOS), min_length=1)
    efectivo: str = bt.EFECTIVO
    fraccion: float = Field(bt.FRACCION, gt=0, le=1)
    ventana: int = Field(bt.VENTANA, ge=2, le=1000)
    costo: float = Field(bt.COSTO, ge=0, le=0.05)
    hoy: date | None = Field(None, description="Se excluye la barra de este día (por "
                                               "defecto, hoy).")


class TramoSalida(BaseModel):
    nombre: str
    desde: date
    hasta: date
    tabla: Tabla


class BacktestSalida(BaseModel):
    fechas: list[date]
    curvas: dict[str, list[float]] = Field(description="Capital (empieza en 1) por "
                                                       "estrategia, alineado con `fechas`.")
    tramos: list[TramoSalida]


# ---- propuestas y órdenes ----

class RebalanceoEntrada(BaseModel):
    capital: float | None = Field(None, gt=0, description="USD; por defecto, la configuración.")
    objetivo: dict[str, float] | None = Field(
        None, description="Fracción por símbolo (0 a 1, suman 1 o menos). Por defecto, la "
                          "cartera fija 2/3.")
    minimo: float = Field(rb.MINIMO, ge=0)
    maximo: float | None = Field(None, gt=0, description="Tope por orden en USD.")
    margen: float = Field(rb.MARGEN, ge=0, le=0.05)

    @model_validator(mode="after")
    def _objetivo_valido(self):
        if self.objetivo is not None:
            if not self.objetivo or any(not 0 <= v <= 1 for v in self.objetivo.values()):
                raise ValueError("Cada peso del objetivo va de 0 a 1.")
            if sum(self.objetivo.values()) > 1 + 1e-9:
                raise ValueError("Los pesos del objetivo suman más de 1.")
        return self


class CopiaEntrada(BaseModel):
    espejo: bool = Field(False, description="Además vende en paper lo que no está en la "
                                            "cartera.")


class OrdenSalida(BaseModel):
    accion: Literal["BUY", "SELL"]
    simbolo: str
    cantidad: int
    limite: float
    con_id: int | None = None
    importe: float


class PropuestaSalida(BaseModel):
    id: str
    tipo: Literal["rebalanceo", "copia", "espejo"]
    estado: Literal["pendiente", "usada", "cancelada", "vencida"]
    cuenta: str
    creada_en: datetime
    vence_en: datetime
    ordenes: list[OrdenSalida]
    parametros: dict[str, Any]
    avisos: list[str]


class OrdenRegistradaSalida(BaseModel):
    id: int
    propuesta_id: str | None
    fecha: datetime
    cuenta: str
    accion: str
    simbolo: str
    con_id: int | None
    cantidad: float
    limite: float
    estado: str
    ejecutadas: float
    precio_medio: float


class Error(BaseModel):
    detail: str
    faltan: list[str] | None = None
