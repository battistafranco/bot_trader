"""Reporte de la cartera guardada en cartera.csv. Solo lectura: no envía órdenes.

    python reporte.py                  # con TWS paper abierto
    python reporte.py --puerto 7496    # con TWS real

Muestra porcentajes, no montos. Guarda el detalle en reporte.csv.
"""
import argparse
import csv
from pathlib import Path

import numpy as np
import pandas as pd
from ib_async import IB, Contract, Stock

CARPETA = Path(__file__).parent
REFERENCIAS = ["SPY", "VT", "QQQ"]
MINIMO_DIAS = 200      # menos historia que esto: queda fuera del cálculo histórico


def historia(ib, contrato):
    barras = ib.reqHistoricalData(
        contrato, endDateTime="", durationStr="1 Y", barSizeSetting="1 day",
        whatToShow="ADJUSTED_LAST", useRTH=True, timeout=120)
    ib.sleep(1)
    return pd.Series([float(b.close) for b in barras],
                     index=pd.to_datetime([b.date for b in barras]), dtype=float)


def resumen(r, spy):
    curva = pd.concat([pd.Series([1.0]), (1 + r).cumprod()])
    return {"Retorno %": (curva.iloc[-1] - 1) * 100,
            "Volatilidad %": r.std() * np.sqrt(252) * 100,
            "Peor caída %": (curva / curva.cummax() - 1).min() * 100,
            "Beta vs SPY": r.cov(spy) / spy.var()}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--puerto", type=int, default=7497)
    puerto = p.parse_args().puerto
    with (CARPETA / "cartera.csv").open() as f:
        filas = list(csv.DictReader(f))

    ib = IB()
    ib.connect("127.0.0.1", puerto, clientId=20, readonly=True)
    try:
        precios, cantidades = {}, {}
        for fila in filas:
            c = Contract(conId=int(fila["conId"]), exchange="SMART")
            ib.qualifyContracts(c)
            s = fila["simbolo"]
            print(f"Descargando {s}...")
            serie = historia(ib, c)
            if serie.empty:
                raise SystemExit(f"Sin datos para {s}; el reporte quedaría incompleto.")
            precios[s], cantidades[s] = serie, float(fila["cantidad"])
        refs = {}
        for s in REFERENCIAS:
            c = Stock(s, "SMART", "USD")
            ib.qualifyContracts(c)
            refs[s] = historia(ib, c)
    finally:
        ib.disconnect()

    valor = pd.Series({s: cantidades[s] * precios[s].iloc[-1] for s in precios})
    peso = (valor / valor.sum()).sort_values(ascending=False)
    print(f"\nPosiciones: {len(peso)}")
    print(f"Las 5 más grandes suman: {peso.head(5).sum():.0%}")
    print(f"Número efectivo de posiciones: {1 / (peso ** 2).sum():.1f}")

    largas = [s for s in peso.index if len(precios[s]) >= MINIMO_DIAS]
    cortas = [s for s in peso.index if s not in largas]
    if cortas:
        print(f"Fuera del cálculo histórico (poca historia): {', '.join(cortas)}"
              f" = {peso[cortas].sum():.1%} de la cartera")

    todo = pd.DataFrame({**{s: precios[s] for s in largas},
                         **{"ref_" + s: v for s, v in refs.items()}}).dropna()
    rend = todo.pct_change().dropna()
    w = peso[largas] / peso[largas].sum()
    cartera = rend[largas] @ w                 # supone los pesos de hoy fijos todo el año

    tabla = pd.DataFrame({"Tu cartera": resumen(cartera, rend["ref_SPY"]),
                          **{s: resumen(rend["ref_" + s], rend["ref_SPY"]) for s in REFERENCIAS}})
    print(f"\nÚltimo año ({rend.index[0].date()} a {rend.index[-1].date()}):")
    print(tabla.round(2).to_string())

    detalle = pd.DataFrame({
        "Peso %": peso * 100,
        # parte de las variaciones de la cartera que aporta cada posición (suma 100)
        "Riesgo %": pd.Series({s: w[s] * rend[s].cov(cartera) / cartera.var() * 100
                               for s in largas}),
        "Correl. QQQ": pd.Series({s: rend[s].corr(rend["ref_QQQ"]) for s in largas}),
    }).loc[peso.index]
    print("\nPor posición:")
    print(detalle.round(2).to_string(na_rep="-"))
    detalle.round(4).to_csv(CARPETA / "reporte.csv", index_label="simbolo")


if __name__ == "__main__":
    main()