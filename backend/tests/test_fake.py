from datetime import date, datetime, timedelta, timezone

import pytest
from datos import caminata

from app.ibkr.fake import (Contract, FakeIB, LimitOrder, NoConectado, OrdenEnSoloLectura,
                           Stock)

PAPER = "DU1234567"


@pytest.fixture
def ib():
    ib = FakeIB(cuentas=[PAPER])
    ib.agregar("SPY", con_id=756733, ultimo=500.0)
    ib.agregar("BIL", con_id=111, diarios=caminata(600, 1, inicial=91))
    ib.connect("127.0.0.1", 7497, clientId=18)
    return ib


def test_sin_conectar_falla():
    ib = FakeIB()
    with pytest.raises(NoConectado):
        ib.managedAccounts()


def test_conexion_registrada(ib):
    assert ib.isConnected()
    assert ib.conexiones == [{"host": "127.0.0.1", "port": 7497, "clientId": 18,
                              "readonly": False}]
    ib.disconnect()
    assert not ib.isConnected()


def test_solo_lectura_rechaza_ordenes():
    ib = FakeIB()
    ib.agregar("SPY", ultimo=500.0)
    ib.connect(readonly=True)
    with pytest.raises(OrdenEnSoloLectura):
        ib.placeOrder(Stock("SPY", "SMART", "USD"), LimitOrder("BUY", 1, 500.0))
    assert ib.enviadas == [] and ib.trades == []


def test_calificar_contratos(ib):
    por_simbolo, por_con_id, desconocido = (Stock("SPY", "SMART", "USD"),
                                            Contract(conId=111, exchange="SMART"),
                                            Stock("ZZZ", "SMART", "USD"))
    assert ib.qualifyContracts(por_simbolo, por_con_id, desconocido) == [por_simbolo,
                                                                         por_con_id]
    assert por_simbolo.conId == 756733 and por_con_id.symbol == "BIL"


def test_historia_diaria_por_duracion(ib):
    barras = ib.reqHistoricalData(Stock("BIL"), durationStr="1 Y", barSizeSetting="1 day")
    assert isinstance(barras[0].date, date)
    assert 250 <= len(barras) <= 262
    assert len(ib.reqHistoricalData(Stock("BIL"), durationStr="15 Y")) == 600
    assert ib.reqHistoricalData(Stock("SPY"), durationStr="1 Y") == []


def test_precio_intradiario_con_antiguedad():
    ahora = datetime(2025, 6, 30, 15, 0, tzinfo=timezone.utc)
    ib = FakeIB(ahora=lambda: ahora, antiguedad_minutos=45)
    ib.agregar("SPY", ultimo=500.0)
    ib.connect()
    barras = ib.reqHistoricalData(Stock("SPY"), durationStr="2 D", barSizeSetting="5 mins")
    assert barras[-1].close == 500.0
    assert barras[-1].date == ahora - timedelta(minutes=45)


def test_orden_llenada_mueve_la_posicion(ib):
    trade = ib.placeOrder(Stock("SPY"), LimitOrder("BUY", 10, 501.0, account=PAPER))
    assert trade.isDone() and trade.orderStatus.status == "Filled"
    assert (trade.orderStatus.filled, trade.orderStatus.avgFillPrice) == (10, 501.0)
    ib.placeOrder(Stock("SPY"), LimitOrder("SELL", 4, 499.0, account=PAPER))
    [pos] = ib.positions(PAPER)
    assert (pos.contract.symbol, pos.position) == ("SPY", 6)
    assert ib.reqAllOpenOrders() == []


def test_orden_viva_y_cancelacion(ib):
    ib.ejecucion["SPY"] = "viva"
    orden = LimitOrder("BUY", 10, 400.0)
    trade = ib.placeOrder(Stock("SPY"), orden)
    assert not trade.isDone()
    assert ib.reqAllOpenOrders() == [trade]
    ib.cancelOrder(orden)
    assert trade.orderStatus.status == "Cancelled" and ib.reqAllOpenOrders() == []
    assert ib.positions() == []


def test_orden_parcial_y_rechazada(ib):
    ib.ejecucion["SPY"] = "parcial"
    parcial = ib.placeOrder(Stock("SPY"), LimitOrder("BUY", 7, 500.0))
    assert (parcial.orderStatus.filled, parcial.orderStatus.remaining) == (3, 4)
    assert not parcial.isDone()
    ib.ejecucion["SPY"] = "rechazar"
    rechazada = ib.placeOrder(Stock("SPY"), LimitOrder("BUY", 7, 500.0))
    assert rechazada.isDone() and rechazada.orderStatus.filled == 0
    assert ib.positions(PAPER)[0].position == 3


def test_ordenes_abiertas_previas(ib):
    previa = ib.agregar_orden_abierta("SPY")
    assert ib.reqAllOpenOrders() == [previa]
    assert ib.enviadas == []


def test_posiciones_por_cuenta():
    ib = FakeIB(cuentas=["DU1", "DU2"])
    ib.agregar("SPY", ultimo=1.0)
    ib.fijar_posicion("DU1", "SPY", 5)
    ib.fijar_posicion("DU2", "SPY", 0)
    ib.connect()
    assert [p.account for p in ib.positions()] == ["DU1"]
    assert ib.positions("DU2") == []
