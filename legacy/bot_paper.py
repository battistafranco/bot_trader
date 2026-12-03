"""Rebalanceo de la cartera fija 2/3, SOLO en cuenta paper de IBKR.

    python bot_paper.py            # muestra las órdenes propuestas, no envía nada
    python bot_paper.py --enviar   # las envía si escribís SI

Para detenerlo: creá un archivo llamado STOP en la misma carpeta.
"""
import argparse
import csv
import math
from datetime import datetime, timezone
from pathlib import Path

from ib_async import IB, LimitOrder, Stock

HOST, PUERTO = "127.0.0.1", 7497     # TWS paper
CAPITAL = 100_000                     # USD que administra el bot, aunque la cuenta tenga más
OBJETIVO = {"SPY": 2 / 15, "QQQ": 2 / 15, "IWM": 2 / 15,
            "XLE": 2 / 15, "XLV": 2 / 15, "BIL": 1 / 3}
MINIMO = 100                         # no operar diferencias menores (USD)
MAXIMO = 0.40 * CAPITAL              # tope por orden (USD)
MARGEN = 0.002                       # precio límite: 0,2% peor que el último
ANTIGUEDAD_MAX = 30                  # minutos; evita operar con mercado cerrado
CARPETA = Path(__file__).parent


def frenar_si_stop():
    if (CARPETA / "STOP").exists():
        raise SystemExit("Existe el archivo STOP: no se hace nada.")


def cuenta_paper(ib):
    cuentas = ib.managedAccounts()
    # las cuentas paper de IBKR empiezan con D
    if len(cuentas) != 1 or not cuentas[0].startswith("D"):
        raise SystemExit("Esto no parece una única cuenta paper. Me detengo.")
    return cuentas[0]


def ultimo_precio(ib, contrato):
    barras = ib.reqHistoricalData(
        contrato, endDateTime="", durationStr="2 D", barSizeSetting="5 mins",
        whatToShow="TRADES", useRTH=True, formatDate=2)
    if not barras:
        raise SystemExit(f"Sin precio para {contrato.symbol}.")
    minutos = (datetime.now(timezone.utc) - barras[-1].date).total_seconds() / 60
    if minutos > ANTIGUEDAD_MAX:
        raise SystemExit(f"Precio viejo de {contrato.symbol}: ¿mercado cerrado? Me detengo.")
    return float(barras[-1].close)


def calcular_ordenes(posiciones, precios):
    ordenes = []
    for simbolo, peso in OBJETIVO.items():
        precio = precios[simbolo]
        deseadas = math.floor(CAPITAL * peso / precio)
        diferencia = deseadas - int(posiciones.get(simbolo, 0))
        if abs(diferencia) * precio < MINIMO:
            continue
        accion = "BUY" if diferencia > 0 else "SELL"
        limite = round(precio * (1 + MARGEN if diferencia > 0 else 1 - MARGEN), 2)
        cantidad = abs(diferencia)
        if cantidad * limite > MAXIMO:
            raise SystemExit(f"La orden de {simbolo} supera el tope. Revisá la cuenta.")
        ordenes.append((accion, simbolo, cantidad, limite))
    return sorted(ordenes, key=lambda o: o[0] != "SELL")   # primero las ventas


def anotar(fila):
    archivo = CARPETA / "ordenes.csv"
    nuevo = not archivo.exists()
    with archivo.open("a", newline="") as f:
        w = csv.writer(f)
        if nuevo:
            w.writerow(["fecha", "accion", "simbolo", "cantidad", "limite",
                        "estado", "ejecutadas", "precio_medio"])
        w.writerow(fila)


def enviar_orden(ib, cuenta, contrato, accion, cantidad, limite):
    frenar_si_stop()
    orden = LimitOrder(accion, cantidad, limite, account=cuenta, tif="DAY")
    trade = ib.placeOrder(contrato, orden)
    for _ in range(60):
        if trade.isDone():
            break
        ib.sleep(1)
    if not trade.isDone():
        ib.cancelOrder(orden)
        ib.sleep(3)
    estado = trade.orderStatus
    anotar([datetime.now().isoformat(timespec="seconds"), accion, contrato.symbol,
            cantidad, limite, estado.status, estado.filled, estado.avgFillPrice])
    print(f"  {accion} {contrato.symbol}: {estado.status}, ejecutadas {estado.filled}")
    return estado.status == "Filled"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--enviar", action="store_true")
    enviar = p.parse_args().enviar
    frenar_si_stop()

    ib = IB()
    ib.connect(HOST, PUERTO, clientId=18, readonly=not enviar)
    try:
        cuenta = cuenta_paper(ib)
        contratos = {s: Stock(s, "SMART", "USD") for s in OBJETIVO}
        ib.qualifyContracts(*contratos.values())
        if enviar:
            abiertas = ib.reqAllOpenOrders()
            if any(t.contract.symbol in OBJETIVO for t in abiertas):
                raise SystemExit("Ya hay órdenes abiertas en estos símbolos. Revisalas en TWS.")
        precios = {s: ultimo_precio(ib, c) for s, c in contratos.items()}
        posiciones = {x.contract.symbol: x.position for x in ib.positions(cuenta)
                      if x.contract.secType == "STK"}
        ordenes = calcular_ordenes(posiciones, precios)

        if not ordenes:
            print("La cartera ya está en el objetivo. No hay órdenes.")
            return
        print(f"Órdenes propuestas (capital asignado: {CAPITAL} USD):")
        for accion, s, cantidad, limite in ordenes:
            print(f"  {accion:4} {cantidad:4} {s:4} límite {limite:8.2f}"
                  f"  (~{cantidad * limite:,.0f} USD)")
        if not enviar:
            print("Modo propuesta: no se envió nada.")
            return
        if input("Escribí SI para enviarlas a la cuenta PAPER: ").strip() != "SI":
            print("Cancelado.")
            return
        for accion, s, cantidad, limite in ordenes:
            completa = enviar_orden(ib, cuenta, contratos[s], accion, cantidad, limite)
            if not completa:
                print("Una orden no se completó. Me detengo; revisá TWS antes de repetir.")
                break
    finally:
        ib.disconnect()


if __name__ == "__main__":
    main()