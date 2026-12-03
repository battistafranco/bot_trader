"""Backtest de seguimiento de tendencia (media de 200 días). No envía órdenes.

Uso:
    pip install ib_async pandas numpy
    python backtest.py            # descarga de IBKR (TWS o IB Gateway abierto, cuenta paper)
    python backtest.py --csv      # reutiliza los precios guardados en precios.csv
"""
import argparse

import numpy as np
import pandas as pd

SIMBOLOS = ["SPY", "QQQ", "IWM", "XLE", "XLV"]
EFECTIVO = "BIL"       # ETF de letras del Tesoro: interés del efectivo
FRACCION = 2 / 3       # invertido en la cartera fija
VENTANA = 200          # días de la media móvil
COSTO = 0.001          # 0,10% por operación (comisión + slippage, supuesto)
HOST, PUERTO = "127.0.0.1", 7497   # TWS paper: 7497, IB Gateway paper: 4002


def descargar_ibkr():
    from ib_async import IB, Stock

    ib = IB()
    ib.connect(HOST, PUERTO, clientId=17, readonly=True)
    series = {}
    try:
        for s in SIMBOLOS + [EFECTIVO]:
            contrato = Stock(s, "SMART", "USD")
            ib.qualifyContracts(contrato)
            barras = ib.reqHistoricalData(
                contrato, endDateTime="", durationStr="15 Y",
                barSizeSetting="1 day", whatToShow="ADJUSTED_LAST",
                useRTH=True, timeout=120)
            if not barras:
                raise RuntimeError(f"IBKR no devolvió datos para {s}")
            series[s] = pd.Series([float(b.close) for b in barras],
                                  index=pd.to_datetime([b.date for b in barras]))
            ib.sleep(2)
    finally:
        ib.disconnect()
    precios = pd.DataFrame(series).dropna()
    precios.to_csv("precios.csv")
    return precios


def simular(precios, usar_filtro, fraccion=1.0, rebalancear=False):
    """Devuelve la curva de capital. Señal al cierre de un día, ejecución al cierre siguiente."""
    efectivo = precios[EFECTIVO].pct_change().to_numpy()
    precios = precios[SIMBOLOS]
    media = precios.rolling(VENTANA).mean()
    arriba = (precios > media).to_numpy()
    rend = precios.pct_change().to_numpy()
    meses = precios.index.to_period("M")
    n = len(precios.columns)

    inicio = VENTANA                       # primer día con señal del día anterior
    pesos = np.zeros(n)                    # lo no invertido rinde como BIL
    capital, curva = 1.0, []
    for i in range(inicio, len(precios)):
        # 1) resultado del día con las posiciones que ya se tenían
        total = 1 + np.dot(pesos, rend[i]) + (1 - pesos.sum()) * efectivo[i]
        capital *= total
        pesos = pesos * (1 + rend[i]) / total
        # 2) al cierre: operar con la señal del cierre anterior
        primer_dia = i == inicio
        cambio_de_mes = meses[i] != meses[i - 1]
        if primer_dia or ((usar_filtro or rebalancear) and cambio_de_mes):
            activo = arriba[i - 1] if usar_filtro else np.ones(n, dtype=bool)
            objetivo = fraccion * activo / n
            capital *= 1 - COSTO * np.abs(objetivo - pesos).sum()
            pesos = objetivo
        curva.append(capital)
    return pd.Series(curva, index=precios.index[inicio:])


def metricas(curva, efectivo):
    base = curva / curva.iloc[0]
    anios = (base.index[-1] - base.index[0]).days / 365.25
    r = base.pct_change().dropna()
    exceso = r - efectivo.reindex(r.index)    # Sharpe: lo ganado por encima del efectivo
    return {
        "Retorno anual %": (base.iloc[-1] ** (1 / anios) - 1) * 100,
        "Volatilidad %": r.std() * np.sqrt(252) * 100,
        "Peor caída %": (base / base.cummax() - 1).min() * 100,
        "Sharpe": exceso.mean() / exceso.std() * np.sqrt(252),
        "10.000 USD terminan en": 10_000 * base.iloc[-1],
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--csv", action="store_true", help="usar precios.csv")
    args = p.parse_args()
    precios = (pd.read_csv("precios.csv", index_col=0, parse_dates=True)
               if args.csv else descargar_ibkr())
    if EFECTIVO not in precios:
        raise SystemExit("A precios.csv le falta BIL: ejecutá sin --csv para descargar de nuevo.")
    precios = precios[precios.index < pd.Timestamp.today().normalize()]  # sin la barra de hoy
    if len(precios) < VENTANA + 500:
        raise SystemExit("Hay muy poca historia para sacar conclusiones.")

    curvas = {"Tendencia": simular(precios, True),
              "Fija 2/3": simular(precios, False, FRACCION, rebalancear=True),
              "Comprar y mantener": simular(precios, False)}
    efectivo = precios[EFECTIVO].pct_change()
    corte = int(len(curvas["Tendencia"]) * 0.6)
    tramos = {"Todo": slice(None), "Primer 60%": slice(0, corte),
              "Último 40%": slice(corte, None)}
    for nombre, tramo in tramos.items():
        fechas = curvas["Tendencia"].iloc[tramo].index
        print(f"\n== {nombre}: {fechas[0].date()} a {fechas[-1].date()} ==")
        tabla = pd.DataFrame({k: metricas(v.iloc[tramo], efectivo) for k, v in curvas.items()})
        print(tabla.round(2).to_string())


if __name__ == "__main__":
    main()