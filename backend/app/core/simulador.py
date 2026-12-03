"""Simulador "qué pasaría si" cambiando pesos. Origen: `legacy/simulador.py`."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

import pandas as pd

from .errores import CarteraVacia, DatosInsuficientes, PesosInvalidos
from .reporte import MINIMO_DIAS, contribucion_riesgo, resumen

EFECTIVO = "EFECTIVO"     # rinde 0%
RESTO = "RESTO"


@dataclass(frozen=True)
class ResultadoSimulacion:
    excluidas: list[str]        # símbolos con poca historia
    desde: pd.Timestamp
    hasta: pd.Timestamp
    actual: pd.Series           # pesos (fracciones)
    nuevo: pd.Series
    tabla: pd.DataFrame         # columnas: "Actual", "Simulada", "Diferencia"
    detalle: pd.DataFrame       # pesos y riesgo, actual y nuevo, por símbolo
    cambiaron: list[str]        # símbolos cuyo peso cambia más de 0,1 punto


def parsear_cambios(cambios: Iterable[str],
                    disponibles: Iterable[str]) -> tuple[dict[str, float], str | None]:
    """Textos como 'NVDA=6' o 'VT=resto' -> ({símbolo: fracción}, símbolo destino)."""
    disponibles = set(disponibles)
    fijos, destino = {}, None
    for texto in cambios:
        simbolo, _, valor = texto.upper().partition("=")
        if simbolo not in disponibles:
            raise PesosInvalidos(f"No tengo datos de {simbolo}.")
        if valor == RESTO:
            if destino:
                raise PesosInvalidos("Usá 'resto' una sola vez.")
            destino = simbolo
            continue
        try:
            numero = float(valor.rstrip("%").replace(",", "."))
        except ValueError:
            raise PesosInvalidos(f"No entiendo '{texto}'. Ejemplo: NVDA=6") from None
        if not 0 <= numero <= 100:
            raise PesosInvalidos("Los pesos van de 0 a 100.")
        fijos[simbolo] = numero / 100
    return fijos, destino


def aplicar_pesos(actual: pd.Series, fijos: Mapping[str, float],
                  destino: str | None = None) -> pd.Series:
    """`actual`: pesos que suman 1. `fijos`: fracciones pedidas. `destino`: recibe la
    diferencia; sin destino, la diferencia se reparte entre los demás en proporción."""
    for s in [*fijos, *([destino] if destino else [])]:
        if s not in actual.index:
            raise PesosInvalidos(f"No tengo datos de {s}.")
    if any(not 0 <= v <= 1 for v in fijos.values()):
        raise PesosInvalidos("Los pesos van de 0 a 100.")
    nuevo = actual.copy()
    for s, v in fijos.items():
        nuevo[s] = v
    libres = [s for s in nuevo.index if s not in fijos and s != destino]
    if destino:
        nuevo[destino] = 1 - nuevo.drop(destino).sum()
        if nuevo[destino] < -1e-9:
            raise PesosInvalidos("Los pesos pedidos superan el 100%.")
    else:
        disponible = 1 - sum(fijos.values())
        if disponible < -1e-9 or nuevo[libres].sum() == 0:
            raise PesosInvalidos("No se pueden repartir esos pesos. Usá ALGO=resto.")
        nuevo[libres] *= disponible / nuevo[libres].sum()
    return nuevo


def aplicar_cambios(actual: pd.Series, cambios: Iterable[str]) -> pd.Series:
    """Igual que `aplicar_pesos`, con los cambios escritos como en la línea de comandos."""
    fijos, destino = parsear_cambios(cambios, actual.index)
    return aplicar_pesos(actual, fijos, destino)


def simular_cartera(precios: pd.DataFrame, cantidades: Mapping[str, float],
                    cambios: Iterable[str] | None = None, *,
                    fijos: Mapping[str, float] | None = None, destino: str | None = None,
                    minimo_dias: int = MINIMO_DIAS,
                    referencia: str = "SPY") -> ResultadoSimulacion:
    """Compara la cartera actual con la simulada sobre la historia de `precios`.

    `precios`: cierres diarios por símbolo (cartera y referencias, incluida `referencia`).
    Los cambios se pasan como textos (`cambios`) o ya interpretados (`fijos`, `destino`).
    """
    cortas = [s for s in precios if precios[s].count() < minimo_dias]
    precios = precios.drop(columns=cortas).dropna()
    if referencia not in precios:
        raise DatosInsuficientes(f"Falta la referencia {referencia}.")
    rend = precios.pct_change().dropna()
    rend[EFECTIVO] = 0.0

    valor = pd.Series({s: q * precios[s].iloc[-1] for s, q in cantidades.items()
                       if s in precios}, dtype=float)
    if valor.empty or valor.sum() == 0:
        raise CarteraVacia("Ninguna posición de la cartera tiene historia suficiente.")
    actual = (valor / valor.sum()).reindex(rend.columns, fill_value=0.0)
    if cambios is not None:
        nuevo = aplicar_cambios(actual, cambios)
    else:
        nuevo = aplicar_pesos(actual, fijos or {}, destino)

    series = {"Actual": rend @ actual, "Simulada": rend @ nuevo}
    tabla = pd.DataFrame({k: resumen(r, rend[referencia]) for k, r in series.items()})
    tabla["Diferencia"] = tabla["Simulada"] - tabla["Actual"]
    detalle = pd.DataFrame({"Peso actual %": actual * 100, "Peso nuevo %": nuevo * 100,
                            "Riesgo actual %": contribucion_riesgo(rend, actual),
                            "Riesgo nuevo %": contribucion_riesgo(rend, nuevo)})
    cambiaron = list(detalle.index[(nuevo - actual).abs() > 0.001])
    return ResultadoSimulacion(cortas, rend.index[0], rend.index[-1], actual, nuevo,
                               tabla, detalle, cambiaron)
