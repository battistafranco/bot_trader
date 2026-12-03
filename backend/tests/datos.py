"""Datos sintéticos fijos (semillas constantes) para los tests."""
from __future__ import annotations

import numpy as np
import pandas as pd

FIN = "2025-06-30"


def caminata(n: int, semilla: int, *, fin: str = FIN, deriva: float = 0.0003,
             vol: float = 0.012, ciclo: float = 0.0, periodo: int = 300,
             inicial: float = 100.0) -> pd.Series:
    """Precios diarios en días hábiles. `ciclo` agrega tendencias que suben y bajan."""
    rng = np.random.default_rng(semilla)
    t = np.arange(n)
    r = rng.normal(deriva + ciclo * np.sin(2 * np.pi * t / periodo + semilla), vol)
    r[0] = 0.0
    indice = pd.bdate_range(end=fin, periods=n)
    return pd.Series(inicial * np.cumprod(1 + r), index=indice).round(2)


def precios_backtest(n: int = 1300) -> pd.DataFrame:
    columnas = {s: caminata(n, i + 1, ciclo=0.002, inicial=50 + 30 * i)
                for i, s in enumerate(["SPY", "QQQ", "IWM", "XLE", "XLV"])}
    columnas["BIL"] = caminata(n, 99, deriva=0.00015, vol=0.0002, inicial=91.0)
    return pd.DataFrame(columnas)
