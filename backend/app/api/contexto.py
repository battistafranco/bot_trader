"""Lo que comparten los endpoints: configuración, base, conexiones IBKR y tareas."""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from sqlalchemy import Engine
from sqlmodel import Session

from app.config import Config
from app.db.sesion import crear_motor, sesion
from app.ibkr.conexion import ApiIBKR, ConexionIBKR, GestorIBKR
from app.tareas import Tareas


@dataclass
class Contexto:
    config: Config
    motor: Engine
    ibkr: GestorIBKR
    tareas: Tareas

    @classmethod
    def crear(cls, config: Config, api: ApiIBKR) -> "Contexto":
        gestor = GestorIBKR(api, puerto_paper=config.puerto_paper,
                            puerto_real=config.puerto_real,
                            client_id_paper=config.client_id_paper,
                            client_id_real=config.client_id_real,
                            timeout_conexion=config.timeout_conexion,
                            timeout_pedido=config.timeout_pedido)
        return cls(config, crear_motor(config.db_url), gestor, Tareas())

    def cerrar(self) -> None:
        self.tareas.cerrar()
        self.ibkr.cerrar()
        self.motor.dispose()


def contexto(request: Request) -> Contexto:
    return request.app.state.contexto


def db(ctx: Contexto = Depends(contexto)) -> Iterator[Session]:
    with sesion(ctx.motor) as s:
        yield s


def conexion(nombre: str, ctx: Contexto) -> ConexionIBKR:
    if nombre not in ctx.ibkr.conexiones:
        raise HTTPException(404, f"No existe la conexión {nombre!r}: usá paper o real.")
    return ctx.ibkr.conexiones[nombre]
