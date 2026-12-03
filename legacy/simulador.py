"""Simulador "qué pasaría si" sobre cartera.csv. Nunca envía órdenes.

    python simulador.py NVDA=6 VT=resto        # NVDA al 6%, la diferencia va a VT
    python simulador.py NVDA=6 SPY=resto       # también SPY, QQQ y VT aunque no los tengas
    python simulador.py NVDA=0 EFECTIVO=resto  # efectivo: rinde 0%
    python simulador.py NVDA=6                 # la diferencia se reparte entre las demás

La primera vez necesita TWS paper abierto (o --puerto 7496); después usa los datos
guardados. Para actualizarlos: --actualizar. Necesita reporte.py en la misma carpeta.
"""
import argparse
import csv

import pandas as pd
from ib_async import IB, Contract, Stock

from reporte import CARPETA, MINIMO_DIAS, REFERENCIAS, historia, resumen

PRECIOS = CARPETA / "precios_cartera.csv"


def leer_cantidades():
    with (CARPETA / "cartera.csv").open() as f:
        return {r["simbolo"]: (int(r["conId"]), float(r["cantidad"])) for r in csv.DictReader(f)}


def descargar(cartera, puerto):
    ib = IB()
    ib.connect("127.0.0.1", puerto, clientId=21, readonly=True)
    try:
        series = {}
        contratos = {s: Contract(conId=c, exchange="SMART") for s, (c, _) in cartera.items()}
        for s in REFERENCIAS:
            contratos.setdefault(s, Stock(s, "SMART", "USD"))
        for s, c in contratos.items():
            ib.qualifyContracts(c)
            print(f"Descargando {s}...")
            series[s] = historia(ib, c)
            if series[s].empty:
                raise SystemExit(f"Sin datos para {s}.")
    finally:
        ib.disconnect()
    precios = pd.DataFrame(series).sort_index()
    precios.to_csv(PRECIOS)
    return precios


def aplicar_cambios(actual, cambios):
    """actual: pesos que suman 1. cambios: textos como 'NVDA=6' o 'VT=resto'."""
    fijos, destino = {}, None
    for texto in cambios:
        simbolo, _, valor = texto.upper().partition("=")
        if simbolo not in actual.index:
            raise SystemExit(f"No tengo datos de {simbolo}.")
        if valor == "RESTO":
            if destino:
                raise SystemExit("Usá 'resto' una sola vez.")
            destino = simbolo
            continue
        try:
            numero = float(valor.rstrip("%").replace(",", "."))
        except ValueError:
            raise SystemExit(f"No entiendo '{texto}'. Ejemplo: NVDA=6")
        if not 0 <= numero <= 100:
            raise SystemExit("Los pesos van de 0 a 100.")
        fijos[simbolo] = numero / 100

    nuevo = actual.copy()
    for s, v in fijos.items():
        nuevo[s] = v
    libres = [s for s in nuevo.index if s not in fijos and s != destino]
    if destino:
        nuevo[destino] = 1 - nuevo.drop(destino).sum()
        if nuevo[destino] < -1e-9:
            raise SystemExit("Los pesos pedidos superan el 100%.")
    else:
        disponible = 1 - sum(fijos.values())
        if disponible < -1e-9 or nuevo[libres].sum() == 0:
            raise SystemExit("No se pueden repartir esos pesos. Usá ALGO=resto.")
        nuevo[libres] *= disponible / nuevo[libres].sum()
    return nuevo


def main():
    p = argparse.ArgumentParser()
    p.add_argument("cambios", nargs="+")
    p.add_argument("--puerto", type=int, default=7497)
    p.add_argument("--actualizar", action="store_true")
    a = p.parse_args()

    cartera = leer_cantidades()
    precios = None
    if PRECIOS.exists() and not a.actualizar:
        precios = pd.read_csv(PRECIOS, index_col=0, parse_dates=True)
        if not set(cartera) <= set(precios.columns):
            precios = None                       # cambió la cartera: descargar de nuevo
    if precios is None:
        precios = descargar(cartera, a.puerto)

    cortas = [s for s in precios if precios[s].count() < MINIMO_DIAS]
    if cortas:
        print(f"Excluidas por poca historia: {', '.join(cortas)}")
    precios = precios.drop(columns=cortas).dropna()
    rend = precios.pct_change().dropna()
    rend["EFECTIVO"] = 0.0

    valor = pd.Series({s: q * precios[s].iloc[-1] for s, (_, q) in cartera.items()
                       if s in precios})
    actual = (valor / valor.sum()).reindex(rend.columns, fill_value=0.0)
    nuevo = aplicar_cambios(actual, a.cambios)

    series = {"Actual": rend @ actual, "Simulada": rend @ nuevo}
    tabla = pd.DataFrame({k: resumen(r, rend["SPY"]) for k, r in series.items()})
    tabla["Diferencia"] = tabla["Simulada"] - tabla["Actual"]
    print(f"\n{rend.index[0].date()} a {rend.index[-1].date()}")
    print(tabla.round(2).to_string())

    def riesgo(w):
        r = rend @ w
        return pd.Series({s: w[s] * rend[s].cov(r) / r.var() * 100 for s in rend})

    detalle = pd.DataFrame({"Peso actual %": actual * 100, "Peso nuevo %": nuevo * 100,
                            "Riesgo actual %": riesgo(actual), "Riesgo nuevo %": riesgo(nuevo)})
    cambiaron = (nuevo - actual).abs() > 0.001
    print("\nPosiciones que cambian:")
    print(detalle[cambiaron].round(1).to_string())


if __name__ == "__main__":
    main()