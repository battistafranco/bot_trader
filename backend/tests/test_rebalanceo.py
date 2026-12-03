import csv

import pytest

from app.core import controles
from app.core import rebalanceo as rb
from app.core.errores import CuentaNoPaper, PrecioViejo, TopeSuperado

PRECIOS = {"SPY": 512.34, "QQQ": 441.10, "IWM": 201.77, "XLE": 91.05, "XLV": 145.6,
           "BIL": 91.52}

CASOS = [
    {},                                                         # cuenta vacía
    {"SPY": 26, "QQQ": 30, "IWM": 66, "XLE": 146, "XLV": 91, "BIL": 364},   # en objetivo
    {"SPY": 40, "QQQ": 10, "IWM": 66, "XLE": 100, "BIL": 500, "AAPL": 3},
    {"SPY": 26.0, "QQQ": 30.0, "IWM": 66.0, "XLE": 147.0, "XLV": 90.0, "BIL": 365.0},
]


def como_tuplas(ordenes):
    return [(o.accion, o.simbolo, o.cantidad, o.limite) for o in ordenes]


@pytest.mark.parametrize("posiciones", CASOS)
def test_ordenes_identicas_al_original(legacy, posiciones):
    original = legacy.cargar("bot_paper")
    assert como_tuplas(rb.calcular_ordenes(posiciones, PRECIOS)) == \
        original.calcular_ordenes(posiciones, PRECIOS)


def test_ventas_antes_que_compras():
    ordenes = rb.calcular_ordenes({"SPY": 40, "BIL": 500}, PRECIOS)
    acciones = [o.accion for o in ordenes]
    assert acciones == sorted(acciones, key=lambda a: a != "SELL")
    assert acciones[0] == "SELL" and "BUY" in acciones


def test_tope_por_orden(legacy):
    original = legacy.cargar("bot_paper")
    posiciones = {"SPY": 1000}
    with pytest.raises(SystemExit):
        original.calcular_ordenes(posiciones, PRECIOS)
    with pytest.raises(TopeSuperado):
        rb.calcular_ordenes(posiciones, PRECIOS)


def test_parametros_configurables():
    ordenes = rb.calcular_ordenes({}, {"SPY": 100.0}, objetivo={"SPY": 0.5},
                                  capital=10_000, maximo=6_000, margen=0.01)
    assert como_tuplas(ordenes) == [("BUY", "SPY", 50, 101.0)]
    assert ordenes[0].importe == 5050.0


def preparar_paper(ib, posiciones):
    for s, p in PRECIOS.items():
        ib.agregar(s, ultimo=p)
    for s, q in posiciones.items():
        ib.fijar_posicion(ib.cuentas[0], s, q)


def lineas_propuesta(ordenes):
    return [f"  {o.accion:4} {o.cantidad:4} {o.simbolo:4} límite {o.limite:8.2f}"
            f"  (~{o.importe:,.0f} USD)" for o in ordenes]


def test_modo_propuesta_igual_que_el_original(legacy, capsys):
    posiciones = CASOS[2]
    preparar_paper(legacy.ib, {s: q for s, q in posiciones.items() if s in PRECIOS})
    original = legacy.cargar("bot_paper")
    legacy.correr(original.main, ["bot_paper.py"])

    ordenes = rb.calcular_ordenes(posiciones, PRECIOS)
    esperado = ["Órdenes propuestas (capital asignado: 100000 USD):",
                *lineas_propuesta(ordenes), "Modo propuesta: no se envió nada.", ""]
    assert capsys.readouterr().out == "\n".join(esperado)
    assert legacy.ib.enviadas == []
    assert [c["readonly"] for c in legacy.ib.conexiones] == [True]


def test_envio_original_contra_el_simulado(legacy, capsys):
    """El simulado alcanza para correr el flujo completo del script original."""
    preparar_paper(legacy.ib, {})
    legacy.ib.ejecucion["IWM"] = "rechazar"
    original = legacy.cargar("bot_paper")
    legacy.correr(original.main, ["bot_paper.py", "--enviar"], respuesta="SI")

    enviadas = [(t.order.action, t.contract.symbol) for t in legacy.ib.enviadas]
    assert enviadas == [("BUY", "SPY"), ("BUY", "QQQ"), ("BUY", "IWM")]   # frena en IWM
    assert legacy.ib.conexiones[0]["readonly"] is False
    with (legacy.carpeta / "ordenes.csv").open() as f:
        estados = [r["estado"] for r in csv.DictReader(f)]
    assert estados == ["Filled", "Filled", "Cancelled"]
    assert "Me detengo" in capsys.readouterr().out
    # en paper quedaron solo las ejecutadas
    con_ids = {i.con_id: s for s, i in legacy.ib.instrumentos.items()}
    en_paper = legacy.ib.posiciones[legacy.ib.cuentas[0]]
    assert {con_ids[c] for c, q in en_paper.items() if q} == {"SPY", "QQQ"}


def test_stop_frena_al_original(legacy):
    (legacy.carpeta / "STOP").touch()
    original = legacy.cargar("bot_paper")
    with pytest.raises(SystemExit, match="STOP"):
        legacy.correr(original.main, ["bot_paper.py", "--enviar"], respuesta="SI")
    assert legacy.ib.conexiones == []


# ---- controles ----

@pytest.mark.parametrize("cuentas, valida", [
    (["DU1234567"], True), (["U1234567"], False), (["DU1", "DU2"], False), ([], False),
])
def test_cuenta_paper_igual_que_el_original(legacy, cuentas, valida):
    legacy.ib.cuentas = cuentas
    legacy.ib.conectado = True
    original = legacy.cargar("bot_paper")
    if valida:
        assert controles.cuenta_paper_unica(cuentas) == original.cuenta_paper(legacy.ib)
    else:
        with pytest.raises(SystemExit):
            original.cuenta_paper(legacy.ib)
        with pytest.raises(CuentaNoPaper):
            controles.cuenta_paper_unica(cuentas)


@pytest.mark.parametrize("minutos, vigente", [(5, True), (29, True), (31, False), (600, False)])
def test_precio_viejo_igual_que_el_original(legacy, minutos, vigente):
    from app.ibkr.fake import Stock

    ib = legacy.ib
    ib.antiguedad_minutos = minutos
    ib.agregar("SPY", ultimo=500.0)
    ib.conectado = True
    original = legacy.cargar("bot_paper")
    barra = ib.reqHistoricalData(Stock("SPY"), barSizeSetting="5 mins")[-1]
    ahora = ib.ahora()
    if vigente:
        assert original.ultimo_precio(ib, Stock("SPY")) == 500.0
        controles.validar_precio_vigente("SPY", barra.date, ahora)
    else:
        with pytest.raises(SystemExit):
            original.ultimo_precio(ib, Stock("SPY"))
        with pytest.raises(PrecioViejo):
            controles.validar_precio_vigente("SPY", barra.date, ahora)


def test_seguir_tras_fallo():
    assert controles.seguir_tras_fallo("BUY", orden_viva=False)
    assert not controles.seguir_tras_fallo("BUY", orden_viva=True)
    assert not controles.seguir_tras_fallo("SELL", orden_viva=False)
    assert not controles.seguir_tras_fallo("SELL", orden_viva=True)


def test_ordenes_abiertas():
    assert controles.con_ordenes_abiertas(["SPY", "AAPL"], ["SPY", "QQQ"]) == {"SPY"}
    assert controles.con_ordenes_abiertas([], ["SPY"]) == set()
