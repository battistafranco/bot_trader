import pandas as pd
import pytest
from datos import precios_backtest

from app.core import backtest as bt
from app.core.errores import DatosInsuficientes


@pytest.fixture
def precios():
    return precios_backtest()


def salida_esperada(resultado: bt.ResultadoBacktest) -> str:
    return "".join(f"\n== {t.nombre}: {t.desde.date()} a {t.hasta.date()} ==\n"
                   f"{t.tabla.round(2).to_string()}\n" for t in resultado.tramos)


def test_salida_igual_que_el_script_original(legacy, capsys, precios):
    ruta = legacy.carpeta / "precios.csv"
    precios.to_csv(ruta)
    original = legacy.cargar("backtest")
    legacy.correr(original.main, ["backtest.py", "--csv"])
    salida = capsys.readouterr().out

    resultado = bt.correr_backtest(pd.read_csv(ruta, index_col=0, parse_dates=True))
    assert salida == salida_esperada(resultado)
    assert legacy.ib.conexiones == []          # con --csv no se conecta


@pytest.mark.parametrize("args", [(True,), (False, 2 / 3, True), (False,),
                                  (True, 0.5, False), (False, 1.0, True)])
def test_curvas_identicas_al_original(legacy, precios, args):
    original = legacy.cargar("backtest")
    pd.testing.assert_series_equal(bt.simular(precios, *args),
                                   original.simular(precios, *args), check_exact=True)


def test_metricas_identicas_al_original(legacy, precios):
    original = legacy.cargar("backtest")
    curva = bt.simular(precios, True)
    efectivo = precios["BIL"].pct_change()
    assert bt.metricas(curva, efectivo) == original.metricas(curva, efectivo)


def test_tramos_cubren_todo_el_periodo(precios):
    resultado = bt.correr_backtest(precios)
    todo, primero, ultimo = resultado.tramos
    curva = resultado.curvas[bt.TENDENCIA]
    assert (todo.desde, todo.hasta) == (curva.index[0], curva.index[-1])
    assert primero.desde == todo.desde and ultimo.hasta == todo.hasta
    assert primero.hasta < ultimo.desde
    assert list(todo.tabla.columns) == [bt.TENDENCIA, bt.FIJA, bt.COMPRAR_Y_MANTENER]


def test_saca_la_barra_de_hoy(precios):
    hoy = precios.index[-1]
    preparado = bt.preparar_precios(precios, hoy=hoy)
    assert preparado.index[-1] == precios.index[-2]


def test_falta_el_efectivo(precios):
    with pytest.raises(DatosInsuficientes, match="BIL"):
        bt.correr_backtest(precios.drop(columns="BIL"))


def test_poca_historia(precios):
    with pytest.raises(DatosInsuficientes, match="poca historia"):
        bt.correr_backtest(precios.iloc[:600])


def test_comprar_y_mantener_sin_costos_extra(precios):
    """Comprar y mantener opera una sola vez: paga el costo solo el primer día."""
    sin_costo = bt.simular(precios, False, costo=0.0)
    con_costo = bt.simular(precios, False)
    assert con_costo.iloc[-1] / sin_costo.iloc[-1] == pytest.approx(1 - bt.COSTO)
