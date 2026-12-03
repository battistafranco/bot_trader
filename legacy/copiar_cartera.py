"""Copia las acciones/ETFs en USD de la cartera real a la cuenta paper de IBKR.

    python copiar_cartera.py exportar          # TWS REAL abierto: solo lee y guarda cartera.csv
    python copiar_cartera.py copiar            # TWS PAPER abierto: muestra las órdenes
    python copiar_cartera.py copiar --enviar   # las envía a paper si escribís SI
    (agregá --espejo para vender además lo que no está en cartera.csv)

Necesita bot_paper.py en la misma carpeta.
"""
import argparse
import csv
import math

from ib_async import IB, Contract

from bot_paper import (CARPETA, HOST, MARGEN, PUERTO, cuenta_paper, enviar_orden,
                       frenar_si_stop, ultimo_precio)

PUERTO_REAL = 7496                 # TWS real (IB Gateway real: 4001)
MAXIMO_ORDEN = 200_000             # tope de seguridad por orden (USD)
ARCHIVO = CARPETA / "cartera.csv"


def exportar():
    """Solo lectura: esta función no envía órdenes."""
    ib = IB()
    ib.connect(HOST, PUERTO_REAL, clientId=19, readonly=True)
    try:
        cuentas = ib.managedAccounts()
        if len(cuentas) != 1:
            raise SystemExit("Hay más de una cuenta; hay que elegir cuál copiar.")
        posiciones = ib.positions(cuentas[0])
    finally:
        ib.disconnect()

    filas = []
    for x in posiciones:
        c = x.contract
        if c.secType == "STK" and c.currency == "USD" and x.position > 0:
            filas.append([c.symbol, c.conId, float(x.position)])
        elif x.position:
            print(f"  No se copia: {c.symbol} ({c.secType}, {c.currency}, {x.position})")
    if not filas:
        raise SystemExit("No encontré acciones ni ETFs en USD para copiar.")
    with ARCHIVO.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["simbolo", "conId", "cantidad"])
        w.writerows(filas)
    print(f"Guardé {len(filas)} posiciones en {ARCHIVO.name}.")


def copiar(enviar, espejo=False):
    frenar_si_stop()
    if not ARCHIVO.exists():
        raise SystemExit("Falta cartera.csv: primero corré 'exportar'.")
    with ARCHIVO.open() as f:
        filas = list(csv.DictReader(f))
    if not filas:
        raise SystemExit("cartera.csv está vacío.")

    ib = IB()
    ib.connect(HOST, PUERTO, clientId=18, readonly=not enviar)
    try:
        cuenta = cuenta_paper(ib)
        if espejo:
            # lo que está en paper y no en cartera.csv pasa a objetivo 0 (se vende)
            en_archivo = {int(r["conId"]) for r in filas}
            for x in ib.positions(cuenta):
                c = x.contract
                if (c.secType == "STK" and c.currency == "USD" and x.position > 0
                        and c.conId not in en_archivo):
                    print(f"  Espejo: {c.symbol} no está en cartera.csv, se vende")
                    filas.append({"simbolo": c.symbol, "conId": c.conId, "cantidad": 0})
        contratos = {int(r["conId"]): Contract(conId=int(r["conId"]), exchange="SMART")
                     for r in filas}
        ib.qualifyContracts(*contratos.values())
        if enviar:
            abiertas = {t.contract.conId for t in ib.reqAllOpenOrders()}
            if abiertas & set(contratos):
                raise SystemExit("Ya hay órdenes abiertas en estos símbolos. Revisalas en TWS.")
        actuales = {x.contract.conId: float(x.position) for x in ib.positions(cuenta)}

        ordenes = []
        for r in filas:
            con_id, real = int(r["conId"]), float(r["cantidad"])
            deseadas = math.floor(real)
            if deseadas != real:
                print(f"  {r['simbolo']}: se copian {deseadas} de {real} (sin fracciones)")
            diferencia = int(deseadas - actuales.get(con_id, 0))
            if diferencia == 0:
                continue
            precio = ultimo_precio(ib, contratos[con_id])
            accion = "BUY" if diferencia > 0 else "SELL"
            limite = round(precio * (1 + MARGEN if diferencia > 0 else 1 - MARGEN), 2)
            if abs(diferencia) * limite > MAXIMO_ORDEN:
                raise SystemExit(f"La orden de {r['simbolo']} supera el tope por orden.")
            ordenes.append((accion, r["simbolo"], con_id, abs(diferencia), limite))
        ordenes.sort(key=lambda o: o[0] != "SELL")

        if not ordenes:
            print("Paper ya coincide con cartera.csv. No hay órdenes.")
            return
        for accion, s, _, cantidad, limite in ordenes:
            print(f"  {accion:4} {cantidad:6} {s:6} límite {limite:9.2f}")
        total = sum(o[3] * o[4] for o in ordenes if o[0] == "BUY")
        print(f"Total de compras: ~{total:,.0f} USD")
        if not enviar:
            print("Modo propuesta: no se envió nada.")
            return
        if input("Escribí SI para enviarlas a la cuenta PAPER: ").strip() != "SI":
            print("Cancelado.")
            return
        pendientes = []
        for accion, s, con_id, cantidad, limite in ordenes:
            if enviar_orden(ib, cuenta, contratos[con_id], accion, cantidad, limite):
                continue
            pendientes.append(s)
            # si falla una venta, o la orden sigue viva, no se sigue
            viva = any(t.contract.conId == con_id for t in ib.reqAllOpenOrders())
            if accion == "SELL" or viva:
                print("Me detengo; revisá TWS antes de repetir.")
                break
        if pendientes:
            print("Sin completar:", ", ".join(pendientes))
    finally:
        ib.disconnect()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("paso", choices=["exportar", "copiar"])
    p.add_argument("--enviar", action="store_true")
    p.add_argument("--espejo", action="store_true",
                   help="además vende en paper lo que no está en cartera.csv")
    a = p.parse_args()
    exportar() if a.paso == "exportar" else copiar(a.enviar, a.espejo)