import csv

import pytest

from app.core import copia
from app.core.errores import CarteraVacia, TopeSuperado
from app.core.rebalanceo import Orden

REAL = "U7654321"
PAPER = "DU1234567"

# símbolo: (conId, tipo, moneda, último precio)
INSTRUMENTOS = {
    "AAPL": (265598, "STK", "USD", 228.40),
    "MSFT": (272093, "STK", "USD", 431.15),
    "VT": (52197301, "STK", "USD", 118.02),
    "NVDA": (4815747, "STK", "USD", 131.70),
    "TSLA": (76792991, "STK", "USD", 251.30),
    "VOD": (8913, "STK", "GBP", 0.71),
    "SPX_OPT": (5555, "OPT", "USD", 12.5),
    "KO": (8894, "STK", "USD", 70.10),
}


def preparar(ib, cuenta, posiciones):
    ib.cuentas = [cuenta]
    for s, (con_id, tipo, moneda, precio) in INSTRUMENTOS.items():
        ib.agregar(s, con_id=con_id, tipo=tipo, moneda=moneda, ultimo=precio)
    for s, q in posiciones.items():
        ib.fijar_posicion(cuenta, s, q)


def como_posicion(p):
    c = p.contract
    return copia.Posicion(c.symbol, c.conId, c.secType, c.currency, p.position)


def posiciones_de(ib, cuenta):
    ib.conectado = True
    try:
        return [como_posicion(p) for p in ib.positions(cuenta)]
    finally:
        ib.conectado = False


# ---- exportar ----

def test_exportar_igual_que_el_original(legacy, capsys):
    preparar(legacy.ib, REAL, {"AAPL": 10.5, "MSFT": 3, "VOD": 100, "SPX_OPT": 2,
                               "TSLA": -5, "VT": 40})
    original = legacy.cargar("copiar_cartera")
    original.exportar()
    salida = capsys.readouterr().out

    filas, descartadas = copia.exportar_cartera(posiciones_de(legacy.ib, REAL))
    with (legacy.carpeta / "cartera.csv").open() as f:
        exportadas = [(r["simbolo"], int(r["conId"]), float(r["cantidad"]))
                      for r in csv.DictReader(f)]
    assert exportadas == [(f.simbolo, f.con_id, f.cantidad) for f in filas]
    esperado = [f"  No se copia: {p.simbolo} ({p.tipo}, {p.moneda}, {p.cantidad})"
                for p in descartadas]
    esperado.append(f"Guardé {len(filas)} posiciones en cartera.csv.")
    assert salida == "\n".join(esperado) + "\n"
    assert {d.simbolo for d in descartadas} == {"VOD", "SPX_OPT", "TSLA"}
    # la cuenta real se abre siempre en solo lectura
    assert legacy.ib.conexiones == [{"host": "127.0.0.1", "port": 7496, "clientId": 19,
                                     "readonly": True}]


def test_exportar_sin_nada_copiable():
    with pytest.raises(CarteraVacia):
        copia.exportar_cartera([copia.Posicion("VOD", 1, "STK", "GBP", 10)])


# ---- copiar ----

CARTERA = [("AAPL", 265598, 10.5), ("MSFT", 272093, 3.0), ("VT", 52197301, 40.0),
           ("NVDA", 4815747, 12.0)]
EN_PAPER = {"MSFT": 5, "VT": 40, "KO": 7, "TSLA": 2}


def escribir_cartera(carpeta, filas):
    with (carpeta / "cartera.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["simbolo", "conId", "cantidad"])
        w.writerows(filas)


def leer_cartera(carpeta):
    with (carpeta / "cartera.csv").open() as f:
        return [copia.FilaCartera(r["simbolo"], int(r["conId"]), float(r["cantidad"]))
                for r in csv.DictReader(f)]


@pytest.mark.parametrize("espejo", [False, True])
def test_copiar_igual_que_el_original(legacy, capsys, espejo):
    preparar(legacy.ib, PAPER, EN_PAPER)
    escribir_cartera(legacy.carpeta, CARTERA)
    original = legacy.cargar("copiar_cartera")
    original.copiar(enviar=False, espejo=espejo)
    salida = capsys.readouterr().out

    filas = leer_cartera(legacy.carpeta)
    paper = posiciones_de(legacy.ib, PAPER)
    agregados = []
    if espejo:
        filas, agregados = copia.agregar_espejo(filas, paper)
    actuales = {p.con_id: p.cantidad for p in paper}
    pedir = copia.con_ids_a_cotizar(filas, actuales)
    precios = {INSTRUMENTOS[f.simbolo][0]: INSTRUMENTOS[f.simbolo][3]
               for f in filas if f.con_id in pedir}
    resultado = copia.calcular_ordenes_copia(filas, actuales, precios)

    esperado = [f"  Espejo: {s} no está en cartera.csv, se vende" for s in agregados]
    esperado += [f"  {s}: se copian {d} de {r} (sin fracciones)"
                 for s, d, r in resultado.fracciones]
    esperado += [f"  {o.accion:4} {o.cantidad:6} {o.simbolo:6} límite {o.limite:9.2f}"
                 for o in resultado.ordenes]
    esperado += [f"Total de compras: ~{resultado.total_compras:,.0f} USD",
                 "Modo propuesta: no se envió nada."]
    assert salida == "\n".join(esperado) + "\n"
    assert legacy.ib.enviadas == []
    assert [c["readonly"] for c in legacy.ib.conexiones] == [True]
    assert sorted(agregados) == (["KO", "TSLA"] if espejo else [])


def test_ordenes_de_copia():
    filas = [copia.FilaCartera(s, c, q) for s, c, q in CARTERA]
    actuales = {272093: 5.0, 52197301: 40.0}
    precios = {265598: 200.0, 272093: 400.0, 4815747: 100.0}
    resultado = copia.calcular_ordenes_copia(filas, actuales, precios)
    assert resultado.ordenes == [
        Orden("SELL", "MSFT", 2, 399.2, 272093),
        Orden("BUY", "AAPL", 10, 200.4, 265598),
        Orden("BUY", "NVDA", 12, 100.2, 4815747),
    ]
    assert resultado.fracciones == [("AAPL", 10, 10.5)]
    assert resultado.total_compras == pytest.approx(10 * 200.4 + 12 * 100.2)
    assert copia.con_ids_a_cotizar(filas, actuales) == [265598, 272093, 4815747]


def test_espejo_no_vende_lo_no_copiable():
    filas = [copia.FilaCartera("AAPL", 1, 5)]
    paper = [copia.Posicion("AAPL", 1, "STK", "USD", 5),
             copia.Posicion("VOD", 2, "STK", "GBP", 10),
             copia.Posicion("TSLA", 3, "STK", "USD", -1),
             copia.Posicion("KO", 4, "STK", "USD", 7)]
    nuevas, agregados = copia.agregar_espejo(filas, paper)
    assert agregados == ["KO"]
    assert nuevas[-1] == copia.FilaCartera("KO", 4, 0.0)


def test_tope_de_copia_igual_que_el_original(legacy):
    preparar(legacy.ib, PAPER, {})
    escribir_cartera(legacy.carpeta, [("MSFT", 272093, 1000.0)])   # ~431.000 USD
    original = legacy.cargar("copiar_cartera")
    with pytest.raises(SystemExit, match="tope"):
        original.copiar(enviar=False)
    with pytest.raises(TopeSuperado):
        copia.calcular_ordenes_copia([copia.FilaCartera("MSFT", 272093, 1000.0)], {},
                                     {272093: 431.15})
