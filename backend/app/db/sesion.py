"""Motor de base de datos y migraciones."""
from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config as ConfigAlembic
from sqlalchemy import Engine, event
from sqlmodel import Session, create_engine

MIGRACIONES = Path(__file__).parent / "migraciones"


def crear_motor(url: str) -> Engine:
    if url.startswith("sqlite"):
        motor = create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(motor, "connect")
        def _pragmas(conexion, _):
            cursor = conexion.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

        return motor
    return create_engine(url, pool_pre_ping=True)


def config_alembic(url: str) -> ConfigAlembic:
    cfg = ConfigAlembic()
    cfg.set_main_option("script_location", str(MIGRACIONES))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def migrar(url: str) -> None:
    """Lleva la base a la última migración."""
    command.upgrade(config_alembic(url), "head")


def sesion(motor: Engine) -> Session:
    return Session(motor, expire_on_commit=False)
