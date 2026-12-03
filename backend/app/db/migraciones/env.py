"""Entorno de Alembic. La URL la pone `app.db.sesion.config_alembic`."""
from alembic import context
from sqlalchemy import engine_from_config, pool
from sqlmodel import SQLModel

from app.db import modelos  # noqa: F401  registra las tablas

objetivo = SQLModel.metadata
config = context.config


def correr_offline() -> None:
    context.configure(url=config.get_main_option("sqlalchemy.url"),
                      target_metadata=objetivo, literal_binds=True,
                      render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


def correr_online() -> None:
    motor = engine_from_config(config.get_section(config.config_ini_section, {}),
                               prefix="sqlalchemy.", poolclass=pool.NullPool)
    with motor.connect() as conexion:
        context.configure(connection=conexion, target_metadata=objetivo,
                          render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    correr_offline()
else:
    correr_online()
