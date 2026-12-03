"""Aplicación FastAPI. Documentación interactiva en /docs; esquema en /openapi.json."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.config import Config
from app.core.errores import (CuentaNoPaper, DatosInsuficientes, ErrorCore, PesosInvalidos,
                              PrecioViejo, TopeSuperado)
from app.db.precios import FaltanPrecios
from app.db.sesion import migrar
from app.ibkr.conexion import ApiIBKR, ErrorIBKR, api_real

from . import rutas_analisis, rutas_ibkr, rutas_ordenes
from .contexto import Contexto

DESCRIPCION = """
API local de bot-trader: cartera de IBKR, reporte, simulación, backtest y propuestas de
órdenes para la cuenta paper.

- Nada de esta API envía órdenes: las propuestas se confirman en la fase 4.
- La cuenta real se lee siempre por una conexión de solo lectura.
- Reporte, simulación y backtest usan la caché de precios; si faltan, responden 409 con
  la lista `faltan` y hay que descargarlos con `POST /precios/descargar`.
"""

ESTADOS = [(FaltanPrecios, 409), (CuentaNoPaper, 409), (PrecioViejo, 409),
           (PesosInvalidos, 422), (TopeSuperado, 422), (DatosInsuficientes, 422),
           (ErrorCore, 422), (ErrorIBKR, 503)]


def _manejar(request: Request, error: Exception) -> JSONResponse:
    estado = next(codigo for tipo, codigo in ESTADOS if isinstance(error, tipo))
    cuerpo = {"detail": str(error)}
    if isinstance(error, FaltanPrecios):
        cuerpo["faltan"] = error.faltan
    return JSONResponse(cuerpo, status_code=estado)


def crear_app(config: Config | None = None, api: ApiIBKR | None = None) -> FastAPI:
    """`api`: cómo crear clientes IBKR; por defecto `ib_async`. Los tests pasan el simulado."""
    config = config or Config.desde_entorno()
    contexto = Contexto.crear(config, api or api_real())

    @asynccontextmanager
    async def ciclo(_app: FastAPI):
        migrar(config.db_url)
        yield
        contexto.cerrar()

    app = FastAPI(title="bot-trader", version="0.1.0", description=DESCRIPCION,
                  lifespan=ciclo)
    app.state.contexto = contexto
    for tipo in {t for t, _ in ESTADOS}:
        app.add_exception_handler(tipo, _manejar)
    for modulo in (rutas_ibkr, rutas_analisis, rutas_ordenes):
        app.include_router(modulo.router)
    return app
