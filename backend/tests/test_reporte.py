import csv

import pandas as pd
import pytest
from datos import caminata

from app.core import reporte as rp
from app.core.errores import DatosInsuficientes

# símbolo: (conId, cantidad, días de historia)
CARTERA = {"NVDA": (4815747, 120.0, 250), "MSFT": (272093, 40.0, 250),
           "KO": (8894, 300.0, 250), "XLE": (4215220, 55.5, 250),
           "PLTR": (444857009, 400.0, 120),      # poca historia
           "VT": (52197301, 90.0, 250), "AAPL": (265598, 25.0, 250)}
REFERENCIAS = {"SPY": 756733, "VT": 52197301, "QQQ": 320227571}


@pytest.fixture
def series():
    precios = {s: caminata(dias, i + 10, vol=0.015 + 0.002 * i, inicial=40 + 25 * i)
               for i, (s, (_, _, dias)) in enumerate(CARTERA.items())}
    refs = {"SPY": caminata(250, 3, vol=0.01, inicial=500),
            "VT": precios["VT"],
            "QQQ": caminata(250, 4, vol=0.013, inicial=440)}
    return precios, refs


def preparar(legacy, precios, refs):
    for s, (con_id, _, _) in CARTERA.items():
        legacy.ib.agregar(s, con_id=con_id, diarios=precios[s])
    for s, con_id in REFERENCIAS.items():
        if s not in CARTERA:
            legacy.ib.agregar(s, con_id=con_id, diarios=refs[s])
    with (legacy.carpeta / "cartera.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["simbolo", "conId", "cantidad"])
        w.writerows([s, c, q] for s, (c, q, _) in CARTERA.items())


def salida_esperada(r: rp.ResultadoReporte) -> str:
    lineas = [f"Descargando {s}..." for s in CARTERA]
    lineas += [f"\nPosiciones: {r.concentracion.posiciones}",
               f"Las 5 más grandes suman: {r.concentracion.top5:.0%}",
               f"Número efectivo de posiciones: {r.concentracion.numero_efectivo:.1f}"]
    if r.cortas:
        lineas.append(f"Fuera del cálculo histórico (poca historia): {', '.join(r.cortas)}"
                      f" = {r.peso_cortas:.1%} de la cartera")
    lineas += [f"\nÚltimo año ({r.desde.date()} a {r.hasta.date()}):",
               r.tabla.round(2).to_string(),
               "\nPor posición:", r.detalle.round(2).to_string(na_rep="-")]
    return "\n".join(lineas) + "\n"


def test_reporte_igual_que_el_original(legacy, capsys, series):
    precios, refs = series
    preparar(legacy, precios, refs)
    original = legacy.cargar("reporte")
    legacy.correr(original.main, ["reporte.py"])
    salida = capsys.readouterr().out

    cantidades = {s: q for s, (_, q, _) in CARTERA.items()}
    resultado = rp.generar_reporte(precios, cantidades, refs)
    assert salida == salida_esperada(resultado)
    csv_original = (legacy.carpeta / "reporte.csv").read_text(encoding="utf-8")
    csv_core = resultado.detalle.round(4).to_csv(index_label="simbolo")
    assert csv_original.replace("\r\n", "\n") == csv_core.replace("\r\n", "\n")
    assert resultado.cortas == ["PLTR"]
    assert legacy.ib.enviadas == []
    assert [c["readonly"] for c in legacy.ib.conexiones] == [True]


def test_riesgo_suma_100(series):
    precios, refs = series
    cantidades = {s: q for s, (_, q, _) in CARTERA.items()}
    r = rp.generar_reporte(precios, cantidades, refs)
    assert r.detalle["Riesgo %"].sum() == pytest.approx(100)
    assert r.detalle["Peso %"].sum() == pytest.approx(100)
    assert r.detalle.loc["PLTR"].isna()[["Riesgo %", "Correl. QQQ"]].all()


def test_concentracion():
    peso = pd.Series([0.25] * 4, index=list("ABCD"))
    c = rp.concentracion(peso)
    assert (c.posiciones, c.top5, c.numero_efectivo) == (4, 1.0, 4.0)


def test_serie_vacia(series):
    precios, refs = series
    precios = {**precios, "KO": pd.Series(dtype=float)}
    with pytest.raises(DatosInsuficientes, match="KO"):
        rp.generar_reporte(precios, {s: 1.0 for s in precios}, refs)


def test_sin_historia_suficiente(series):
    precios, refs = series
    with pytest.raises(DatosInsuficientes):
        rp.generar_reporte({"PLTR": precios["PLTR"]}, {"PLTR": 1.0}, refs)
