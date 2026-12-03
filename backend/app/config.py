"""Configuración del backend, leída de variables de entorno (prefijo BOT_).

En la fase 2 la configuración de IBKR pasa a ser por usuario.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, fields

HOST = "127.0.0.1"           # todos los servicios y TWS: solo local (regla 4)
PUERTOS_REALES = frozenset({7496, 4001})   # TWS real, IB Gateway real


@dataclass(frozen=True)
class Config:
    db_url: str = "sqlite:///./bot_trader.db"
    puerto_paper: int = 7497
    puerto_real: int = 7496
    client_id_paper: int = 30
    client_id_real: int = 31
    timeout_conexion: float = 10.0          # segundos para conectar con TWS
    timeout_pedido: float = 180.0           # segundos máximos por pedido a IBKR
    pausa_descargas: float = 1.0            # segundos entre descargas (límites de IBKR)
    vigencia_propuesta_min: int = 5         # minutos hasta que vence una propuesta
    antiguedad_max_min: float = 30.0        # minutos máximos del último precio
    capital: float = 100_000.0              # USD que administra el rebalanceo
    referencias: tuple[str, ...] = field(default=("SPY", "VT", "QQQ"))

    @classmethod
    def desde_entorno(cls, entorno: dict[str, str] | None = None) -> "Config":
        entorno = os.environ if entorno is None else entorno
        valores = {}
        for f in fields(cls):
            texto = entorno.get(f"BOT_{f.name.upper()}")
            if texto is None:
                continue
            tipo = type(getattr(cls, f.name, None)) if f.name != "referencias" else tuple
            if tipo is tuple:
                valores[f.name] = tuple(s.strip().upper() for s in texto.split(",") if s.strip())
            else:
                valores[f.name] = tipo(texto)
        return cls(**valores)
