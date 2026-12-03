import csv

import pandas as pd
import pytest
from datos import caminata

from app.core import simulador as sim
from app.core.errores import PesosInvalidos

CARTERA = {"NVDA": (4815747, 120.0), "MSFT": (272093, 40.0), "KO": (8894, 300.0),
           "VT": (52197301, 90.0), "PLTR": (444857009, 400.0)}


@pytest.fixture
def precios():
    columnas = {s: caminata(120 if s == "PLTR" else 250, i + 20, vol=0.012 + 0.003 * i,
                            inicial=30 + 40 * i)
                for i, s in enumerate(CARTERA)}
    columnas["SPY"] = caminata(250, 3, vol=0.01, inicial=500)
    columnas["QQQ"] = caminata(250, 4, vol=0.013, inicial=440)
    return pd.DataFrame(columnas)


def preparar(carpeta, precios):
    with (carpeta / "cartera.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["simbolo", "conId", "cantidad"])
        w.writerows([s, c, q] for s, (c, q) in CARTERA.items())
    ruta = carpeta / "precios_cartera.csv"
    precios.to_csv(ruta)
    return pd.read_csv(ruta, index_col=0, parse_dates=True)


def salida_esperada(r: sim.ResultadoSimulacion) -> str:
    lineas = [f"Excluidas por poca historia: {', '.join(r.excluidas)}"] if r.excluidas else []
    lineas += [f"\n{r.desde.date()} a {r.hasta.date()}", r.tabla.round(2).to_string(),
               "\nPosiciones que cambian:", r.detalle.loc[r.cambiaron].round(1).to_string()]
    return "\n".join(lineas) + "\n"


@pytest.mark.parametrize("cambios", [
    ["NVDA=6", "VT=resto"],
    ["NVDA=6"],
    ["nvda=0", "efectivo=resto"],
    ["MSFT=0%", "SPY=resto"],
    ["KO=12,5", "QQQ=20", "NVDA=resto"],
])
def test_simulacion_igual_que_el_original(legacy, capsys, precios, cambios):
    leidos = preparar(legacy.carpeta, precios)
    original = legacy.cargar("simulador")
    legacy.correr(original.main, ["simulador.py", *cambios])
    salida = capsys.readouterr().out

    cantidades = {s: q for s, (_, q) in CARTERA.items()}
    resultado = sim.simular_cartera(leidos, cantidades, cambios)
    assert salida == salida_esperada(resultado)
    assert resultado.excluidas == ["PLTR"]
    assert legacy.ib.conexiones == []          # usó los precios guardados


VALIDOS = [["NVDA=6", "VT=resto"], ["NVDA=6"], ["VT=0"], ["NVDA=50", "KO=50"],
           ["SPY=resto"], ["NVDA=0", "EFECTIVO=resto"],
           ["MSFT=10%", "SPY=5"]]
INVALIDOS = [["ZZZ=5"], ["NVDA=6", "VT=resto", "KO=resto"], ["NVDA=abc"], ["NVDA=150"],
             ["NVDA=80", "KO=80", "VT=resto"], ["NVDA=60", "KO=60"], ["NVDA=-1"],
             ["NVDA=100", "EFECTIVO=resto"]]


@pytest.fixture
def actual():
    pesos = pd.Series({"NVDA": 0.3, "MSFT": 0.2, "KO": 0.25, "VT": 0.25, "SPY": 0.0,
                       "EFECTIVO": 0.0})
    return pesos


@pytest.mark.parametrize("cambios", VALIDOS)
def test_aplicar_cambios_igual_que_el_original(legacy, actual, cambios):
    original = legacy.cargar("simulador")
    pd.testing.assert_series_equal(sim.aplicar_cambios(actual, cambios),
                                   original.aplicar_cambios(actual, cambios),
                                   check_exact=True)


@pytest.mark.parametrize("cambios", INVALIDOS)
def test_cambios_invalidos_igual_que_el_original(legacy, actual, cambios):
    original = legacy.cargar("simulador")
    with pytest.raises(SystemExit):
        original.aplicar_cambios(actual, cambios)
    with pytest.raises(PesosInvalidos):
        sim.aplicar_cambios(actual, cambios)


def test_pesos_estructurados_igual_que_texto(precios):
    cantidades = {s: q for s, (_, q) in CARTERA.items()}
    texto = sim.simular_cartera(precios, cantidades, ["NVDA=6", "VT=resto"])
    estructurado = sim.simular_cartera(precios, cantidades, fijos={"NVDA": 0.06},
                                       destino="VT")
    pd.testing.assert_frame_equal(texto.tabla, estructurado.tabla)
    assert estructurado.nuevo.sum() == pytest.approx(1)
    assert estructurado.nuevo["NVDA"] == 0.06


def test_peso_fuera_de_rango_estructurado(actual):
    with pytest.raises(PesosInvalidos):
        sim.aplicar_pesos(actual, {"NVDA": 1.5})
    with pytest.raises(PesosInvalidos):
        sim.aplicar_pesos(actual, {"ZZZ": 0.1})
