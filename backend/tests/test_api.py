"""Cada endpoint de la API, con los clientes IBKR simulados (fixture `api`)."""
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
from conftest import CUENTA_PAPER, CUENTA_REAL
from datos import caminata, precios_backtest

from app.core import backtest as bt
from app.core import copia
from app.core import rebalanceo as rb
from app.core.reporte import generar_reporte
from app.core.simulador import simular_cartera
from app.db.modelos import OrdenRegistrada, Propuesta
from app.db.sesion import sesion

BACKTEST = precios_backtest()          # SPY QQQ IWM XLE XLV BIL, 1300 días
# símbolo: (conId, cantidad en la cuenta real, serie)
CARTERA = {
    "NVDA": (4815747, 120.0, caminata(260, 30, vol=0.02, inicial=120)),
    "MSFT": (272093, 40.5, caminata(260, 31, inicial=420)),
    "KO": (8894, 300.0, caminata(260, 32, vol=0.008, inicial=60)),
    "VT": (52197301, 90.0, caminata(260, 33, vol=0.009, inicial=110)),
    "PLTR": (444857009, 400.0, caminata(120, 34, vol=0.03, inicial=25)),
}
NO_COPIABLES = {"VOD": (8913, "STK", "GBP", 100.0), "SPX_OPT": (5555, "OPT", "USD", 2.0)}


def poblar(ib):
    """Mismos instrumentos y precios en un cliente simulado."""
    for i, (s, serie) in enumerate(BACKTEST.items()):
        ib.agregar(s, con_id=1000 + i, diarios=serie)
    for s, (con_id, _, serie) in CARTERA.items():
        ib.agregar(s, con_id=con_id, diarios=serie)
    for s, (con_id, tipo, moneda, _) in NO_COPIABLES.items():
        ib.agregar(s, con_id=con_id, tipo=tipo, moneda=moneda, ultimo=1.0)


@pytest.fixture
def entorno(api):
    poblar(api.paper)
    poblar(api.real)
    for s, (_, q, _) in CARTERA.items():
        api.real.fijar_posicion(CUENTA_REAL, s, q)
    for s, (_, _, _, q) in NO_COPIABLES.items():
        api.real.fijar_posicion(CUENTA_REAL, s, q)
    return api


@pytest.fixture
def con_cartera(entorno):
    assert entorno.cliente.post("/cartera/exportar").status_code == 200
    return entorno


@pytest.fixture
def con_precios(con_cartera):
    tarea = con_cartera.esperar_tarea(con_cartera.cliente.post("/precios/descargar", json={}))
    assert tarea["estado"] == "completada", tarea
    return con_cartera


def ultimo_anio(serie):
    return serie[serie.index > serie.index[-1] - pd.DateOffset(years=1)]


# ---- estado y conexiones ----

def test_estado_no_conecta(entorno):
    r = entorno.cliente.get("/estado")
    assert r.status_code == 200
    conexiones = {c["nombre"]: c for c in r.json()["conexiones"]}
    assert conexiones["paper"]["puerto"] == 7497 and conexiones["real"]["puerto"] == 7496
    assert not conexiones["paper"]["conectado"] and conexiones["paper"]["tipo"] == "desconocido"
    assert all(c["readonly"] for c in conexiones.values())
    assert entorno.paper.conexiones == [] and entorno.real.conexiones == []


def test_conectar_y_desconectar(entorno):
    c = entorno.cliente
    paper = c.post("/conexiones/paper/conectar").json()
    real = c.post("/conexiones/real/conectar").json()
    assert (paper["conectado"], paper["tipo"], paper["cuentas"]) == (True, "paper",
                                                                     [CUENTA_PAPER])
    assert (real["tipo"], real["readonly"]) == ("real", True)
    assert entorno.real.conexiones[0]["readonly"] is True
    estado = {x["nombre"]: x["conectado"] for x in c.get("/estado").json()["conexiones"]}
    assert estado == {"paper": True, "real": True}
    assert c.post("/conexiones/paper/desconectar").json()["conectado"] is False
    assert c.post("/conexiones/otra/conectar").status_code == 404


def test_tws_cerrado_da_503(entorno):
    entorno.paper.disponible = False
    r = entorno.cliente.post("/conexiones/paper/conectar")
    assert r.status_code == 503 and "7497" in r.json()["detail"]
    estado = entorno.cliente.get("/estado").json()["conexiones"][0]
    assert estado["error"] and not estado["conectado"]


def test_reconexion_por_la_api(entorno):
    entorno.cliente.post("/conexiones/paper/conectar")
    entorno.paper.cortar()
    assert entorno.cliente.get("/estado").json()["conexiones"][0]["conectado"] is False
    assert entorno.cliente.post("/conexiones/paper/conectar").json()["conectado"] is True
    assert len(entorno.paper.conexiones) == 2


# ---- cartera ----

def test_cartera_vacia(entorno):
    assert entorno.cliente.get("/cartera").json() == {"exportada_en": None, "posiciones": []}


def test_exportar_cartera(entorno):
    r = entorno.cliente.post("/cartera/exportar")
    assert r.status_code == 200, r.text
    datos = r.json()
    assert [(p["simbolo"], p["con_id"], p["cantidad"]) for p in datos["posiciones"]] == \
        [(s, c, q) for s, (c, q, _) in CARTERA.items()]
    assert {d["simbolo"] for d in datos["descartadas"]} == set(NO_COPIABLES)
    assert entorno.real.conexiones == [{"host": "127.0.0.1", "port": 7496, "clientId": 31,
                                        "readonly": True}]
    guardada = entorno.cliente.get("/cartera").json()
    assert guardada["posiciones"] == datos["posiciones"] and guardada["exportada_en"]


def test_exportar_reemplaza_la_anterior(entorno):
    entorno.cliente.post("/cartera/exportar")
    entorno.real.fijar_posicion(CUENTA_REAL, "KO", 0)
    entorno.cliente.post("/cartera/exportar")
    simbolos = [p["simbolo"] for p in entorno.cliente.get("/cartera").json()["posiciones"]]
    assert "KO" not in simbolos and len(simbolos) == len(CARTERA) - 1


def test_exportar_con_varias_cuentas(entorno):
    entorno.real.cuentas = [CUENTA_REAL, "U0000001"]
    r = entorno.cliente.post("/cartera/exportar")
    assert r.status_code == 422 and "más de una cuenta" in r.json()["detail"]
    r = entorno.cliente.post("/cartera/exportar", json={"cuenta": CUENTA_REAL})
    assert r.status_code == 200
    r = entorno.cliente.post("/cartera/exportar", json={"cuenta": "U9"})
    assert r.status_code == 422


# ---- precios y tareas ----

def test_descargar_precios_de_la_cartera(con_cartera):
    c = con_cartera.cliente
    assert c.get("/precios").json() == []
    r = c.post("/precios/descargar", json={})
    assert r.status_code == 202 and r.json()["total"] == len(CARTERA) + 2   # + SPY, QQQ
    tarea = con_cartera.esperar_tarea(r)
    assert (tarea["estado"], tarea["progreso"], tarea["hechos"]) == ("completada", 1.0, 7)
    assert set(tarea["resultado"]["guardados"]) == {*CARTERA, "SPY", "QQQ"}
    series = {x["simbolo"]: x for x in c.get("/precios").json()}
    assert series["PLTR"]["dias"] == 120 and series["NVDA"]["con_id"] == 4815747
    assert series["SPY"]["dias"] == len(ultimo_anio(BACKTEST["SPY"]))
    assert [x["id"] for x in c.get("/tareas").json()] == [tarea["id"]]


def test_descargar_con_errores_por_simbolo(entorno):
    r = entorno.cliente.post("/precios/descargar",
                             json={"simbolos": ["spy", "ZZZZ"], "duracion": "15 Y"})
    tarea = entorno.esperar_tarea(r)
    assert tarea["estado"] == "completada"
    assert tarea["resultado"]["guardados"] == {"SPY": 1300}
    assert "ZZZZ" in tarea["resultado"]["errores"]


def test_descargar_con_tws_cerrado(entorno):
    entorno.paper.disponible = False
    tarea = entorno.esperar_tarea(entorno.cliente.post("/precios/descargar",
                                                       json={"simbolos": ["SPY"]}))
    assert tarea["estado"] == "fallida" and "7497" in tarea["error"]


def test_descargar_por_la_cuenta_real_en_solo_lectura(entorno):
    tarea = entorno.esperar_tarea(entorno.cliente.post(
        "/precios/descargar", json={"simbolos": ["SPY"], "conexion": "real"}))
    assert tarea["estado"] == "completada"
    assert [x["readonly"] for x in entorno.real.conexiones] == [True]


@pytest.mark.parametrize("cuerpo", [{"duracion": "15 años"}, {"duracion": "0 Y"},
                                    {"conexion": "otra"}])
def test_descargar_valida_la_entrada(entorno, cuerpo):
    assert entorno.cliente.post("/precios/descargar",
                                json={"simbolos": ["SPY"], **cuerpo}).status_code == 422


def test_descargar_sin_simbolos(entorno):
    r = entorno.cliente.post("/precios/descargar", json={"simbolos": [" "]})
    assert r.status_code == 422


def test_descargar_sin_cartera_baja_las_referencias(entorno):
    tarea = entorno.esperar_tarea(entorno.cliente.post("/precios/descargar", json={}))
    assert set(tarea["resultado"]["guardados"]) == {"SPY", "VT", "QQQ"}


def test_tarea_inexistente(entorno):
    assert entorno.cliente.get("/tareas/no-existe").status_code == 404


# ---- reporte ----

def test_reporte_sin_cartera(entorno):
    r = entorno.cliente.get("/reporte")
    assert r.status_code == 422 and "cartera" in r.json()["detail"]


def test_reporte_sin_precios(con_cartera):
    r = con_cartera.cliente.get("/reporte")
    assert r.status_code == 409
    assert r.json()["faltan"] == sorted([*CARTERA, "SPY", "QQQ"])


def test_reporte(con_precios):
    r = con_precios.cliente.get("/reporte")
    assert r.status_code == 200, r.text
    datos = r.json()

    esperado = generar_reporte(
        {s: ultimo_anio(v[2]) for s, v in CARTERA.items()},
        {s: v[1] for s, v in CARTERA.items()},
        {s: ultimo_anio(BACKTEST[s]) if s in BACKTEST else ultimo_anio(CARTERA[s][2])
         for s in ("SPY", "VT", "QQQ")})
    assert datos["cortas"] == ["PLTR"] and datos["posiciones"] == len(CARTERA)
    assert datos["top5_pct"] == pytest.approx(esperado.concentracion.top5 * 100)
    assert datos["numero_efectivo"] == pytest.approx(esperado.concentracion.numero_efectivo)
    for col, filas in esperado.tabla.items():
        for fila, valor in filas.items():
            assert datos["tabla"][col][fila] == pytest.approx(valor), (col, fila)
    detalle = {f["simbolo"]: f for f in datos["detalle"]}
    assert detalle["PLTR"]["riesgo_pct"] is None
    assert detalle["NVDA"]["riesgo_pct"] == pytest.approx(
        esperado.detalle.loc["NVDA", "Riesgo %"])
    assert sum(f["peso_pct"] for f in datos["detalle"]) == pytest.approx(100)


# ---- simulación ----

def test_simulacion_con_cambios(con_precios):
    r = con_precios.cliente.post("/simulacion", json={"cambios": ["NVDA=6", "VT=resto"]})
    assert r.status_code == 200, r.text
    datos = r.json()
    series = {s: ultimo_anio(v[2]) for s, v in CARTERA.items()}
    series |= {s: ultimo_anio(BACKTEST[s]) for s in ("SPY", "QQQ")}
    esperado = simular_cartera(pd.DataFrame(series).sort_index(),
                               {s: v[1] for s, v in CARTERA.items()}, ["NVDA=6", "VT=resto"])
    assert datos["excluidas"] == ["PLTR"] and datos["cambiaron"] == esperado.cambiaron
    assert datos["tabla"]["Diferencia"]["Retorno %"] == pytest.approx(
        esperado.tabla.loc["Retorno %", "Diferencia"])
    nuevo = {f["simbolo"]: f["peso_nuevo_pct"] for f in datos["detalle"]}
    assert nuevo["NVDA"] == pytest.approx(6) and sum(nuevo.values()) == pytest.approx(100)


def test_simulacion_con_pesos(con_precios):
    texto = con_precios.cliente.post("/simulacion", json={"cambios": ["NVDA=6", "VT=resto"]})
    pesos = con_precios.cliente.post("/simulacion",
                                     json={"pesos": {"nvda": 6}, "destino": "vt"})
    assert pesos.status_code == 200
    assert pesos.json()["tabla"] == texto.json()["tabla"]


@pytest.mark.parametrize("cuerpo", [{}, {"cambios": ["NVDA=6"], "pesos": {"NVDA": 6}},
                                    {"cambios": ["NVDA=6"], "destino": "VT"},
                                    {"cambios": ["NVDA=150"]}, {"cambios": ["ZZZ=5"]},
                                    {"pesos": {"NVDA": 60, "KO": 60}}])
def test_simulacion_invalida(con_precios, cuerpo):
    assert con_precios.cliente.post("/simulacion", json=cuerpo).status_code == 422


# ---- backtest ----

def test_backtest_sin_precios(entorno):
    r = entorno.cliente.post("/backtest", json={})
    assert r.status_code == 409 and set(r.json()["faltan"]) == set(BACKTEST)


def test_backtest(entorno):
    tarea = entorno.esperar_tarea(entorno.cliente.post(
        "/precios/descargar", json={"simbolos": list(BACKTEST), "duracion": "15 Y"}))
    assert tarea["estado"] == "completada"
    r = entorno.cliente.post("/backtest", json={})
    assert r.status_code == 200, r.text
    datos = r.json()

    esperado = bt.correr_backtest(BACKTEST)
    curva = esperado.curvas[bt.TENDENCIA]
    assert len(datos["fechas"]) == len(curva)
    assert datos["fechas"][0] == curva.index[0].date().isoformat()
    for nombre, serie in esperado.curvas.items():
        assert datos["curvas"][nombre] == pytest.approx(serie.tolist())
    assert [t["nombre"] for t in datos["tramos"]] == ["Todo", "Primer 60%", "Último 40%"]
    todo = esperado.tramos[0].tabla
    assert datos["tramos"][0]["tabla"][bt.FIJA]["Sharpe"] == pytest.approx(
        todo.loc["Sharpe", bt.FIJA])


def test_backtest_con_parametros(entorno):
    entorno.esperar_tarea(entorno.cliente.post(
        "/precios/descargar", json={"simbolos": ["SPY", "QQQ", "BIL"], "duracion": "15 Y"}))
    r = entorno.cliente.post("/backtest", json={"simbolos": ["SPY", "QQQ"], "ventana": 50,
                                                "costo": 0, "fraccion": 0.5})
    assert r.status_code == 200, r.text
    esperado = bt.correr_backtest(BACKTEST[["SPY", "QQQ", "BIL"]], simbolos=["SPY", "QQQ"],
                                  ventana=50, costo=0, fraccion=0.5)
    assert r.json()["curvas"][bt.FIJA] == pytest.approx(esperado.curvas[bt.FIJA].tolist())
    corto = entorno.cliente.post("/backtest", json={"simbolos": ["SPY", "QQQ"],
                                                    "ventana": 1000})
    assert corto.status_code == 422 and "poca historia" in corto.json()["detail"]
    assert entorno.cliente.post("/backtest", json={"costo": 0.5}).status_code == 422


# ---- propuestas ----

def test_propuesta_de_rebalanceo(entorno):
    entorno.paper.fijar_posicion(CUENTA_PAPER, "SPY", 500)
    entorno.paper.fijar_posicion(CUENTA_PAPER, "BIL", 10)
    r = entorno.cliente.post("/propuestas/rebalanceo", json={})
    assert r.status_code == 201, r.text
    p = r.json()

    precios = {s: float(BACKTEST[s].iloc[-1]) for s in rb.OBJETIVO}
    esperado = rb.calcular_ordenes({"SPY": 500, "BIL": 10}, precios, capital=100_000)
    assert [(o["accion"], o["simbolo"], o["cantidad"], o["limite"]) for o in p["ordenes"]] \
        == [(o.accion, o.simbolo, o.cantidad, o.limite) for o in esperado]
    assert p["ordenes"][0]["accion"] == "SELL"
    assert (p["tipo"], p["estado"], p["cuenta"]) == ("rebalanceo", "pendiente", CUENTA_PAPER)
    vence = datetime.fromisoformat(p["vence_en"]) - datetime.fromisoformat(p["creada_en"])
    assert vence == timedelta(minutes=5)
    assert p["parametros"]["precios"]["SPY"] == precios["SPY"]
    assert all(c["readonly"] for c in entorno.paper.conexiones)


def test_rebalanceo_con_parametros(entorno):
    r = entorno.cliente.post("/propuestas/rebalanceo",
                             json={"capital": 10_000, "objetivo": {"spy": 0.3, "bil": 0.3}})
    assert r.status_code == 201, r.text
    assert {o["simbolo"] for o in r.json()["ordenes"]} == {"SPY", "BIL"}
    malo = entorno.cliente.post("/propuestas/rebalanceo", json={"objetivo": {"SPY": 0.8,
                                                                            "BIL": 0.8}})
    assert malo.status_code == 422


def test_rebalanceo_con_cuenta_real_en_el_puerto_paper(entorno):
    entorno.paper.cuentas = ["U7654321"]
    r = entorno.cliente.post("/propuestas/rebalanceo")
    assert r.status_code == 409 and "paper" in r.json()["detail"]


def test_rebalanceo_con_precio_viejo(entorno):
    entorno.paper.antiguedad_minutos = 45
    r = entorno.cliente.post("/propuestas/rebalanceo")
    assert r.status_code == 409 and "viejo" in r.json()["detail"]


def test_rebalanceo_tope_superado(entorno):
    entorno.paper.fijar_posicion(CUENTA_PAPER, "SPY", 5000)
    r = entorno.cliente.post("/propuestas/rebalanceo")
    assert r.status_code == 422 and "tope" in r.json()["detail"]


def test_rebalanceo_con_tws_cerrado(entorno):
    entorno.paper.disponible = False
    assert entorno.cliente.post("/propuestas/rebalanceo").status_code == 503


def test_rebalanceo_avisa_ordenes_abiertas(entorno):
    entorno.paper.agregar_orden_abierta("QQQ")
    avisos = entorno.cliente.post("/propuestas/rebalanceo").json()["avisos"]
    assert len(avisos) == 1 and "QQQ" in avisos[0]


def test_propuesta_de_copia(con_cartera):
    paper = con_cartera.paper
    paper.fijar_posicion(CUENTA_PAPER, "MSFT", 50)
    paper.fijar_posicion(CUENTA_PAPER, "KO", 300)
    paper.fijar_posicion(CUENTA_PAPER, "SPY", 7)
    r = con_cartera.cliente.post("/propuestas/copia", json={})
    assert r.status_code == 201, r.text
    p = r.json()

    filas = [copia.FilaCartera(s, c, q) for s, (c, q, _) in CARTERA.items()]
    actuales = {272093: 50.0, 8894: 300.0, 1000: 7.0}
    precios = {c: float(serie.iloc[-1]) for _, (c, _, serie) in CARTERA.items()}
    esperado = copia.calcular_ordenes_copia(filas, actuales, precios)
    assert [(o["accion"], o["simbolo"], o["cantidad"], o["limite"], o["con_id"])
            for o in p["ordenes"]] == \
        [(o.accion, o.simbolo, o.cantidad, o.limite, o.con_id) for o in esperado.ordenes]
    assert p["tipo"] == "copia" and "SPY" not in {o["simbolo"] for o in p["ordenes"]}
    assert any("MSFT: se copian 40 de 40.5" in a for a in p["avisos"])
    assert p["parametros"]["total_compras"] == pytest.approx(esperado.total_compras)


def test_propuesta_espejo(con_cartera):
    con_cartera.paper.fijar_posicion(CUENTA_PAPER, "SPY", 7)
    p = con_cartera.cliente.post("/propuestas/copia", json={"espejo": True}).json()
    assert p["tipo"] == "espejo"
    assert p["ordenes"][0] == {**p["ordenes"][0], "accion": "SELL", "simbolo": "SPY",
                               "cantidad": 7}
    assert any("SPY no está en la cartera" in a for a in p["avisos"])


def test_copia_sin_cartera(entorno):
    r = entorno.cliente.post("/propuestas/copia")
    assert r.status_code == 422 and "cartera" in r.json()["detail"]


def test_copia_tope_superado(con_cartera):
    con_cartera.paper.fijar_posicion(CUENTA_PAPER, "MSFT", 2000)
    r = con_cartera.cliente.post("/propuestas/copia")
    assert r.status_code == 422 and "tope" in r.json()["detail"]


def test_listar_y_ver_propuestas(entorno):
    c = entorno.cliente
    primera = c.post("/propuestas/rebalanceo").json()
    segunda = c.post("/propuestas/rebalanceo", json={"capital": 50_000}).json()
    assert [p["id"] for p in c.get("/propuestas").json()] == [segunda["id"], primera["id"]]
    assert c.get("/propuestas?limite=1").json()[0]["id"] == segunda["id"]
    assert c.get(f"/propuestas/{primera['id']}").json() == primera
    assert c.get("/propuestas/no-existe").status_code == 404


def test_propuesta_vencida(entorno):
    p = entorno.cliente.post("/propuestas/rebalanceo").json()
    with sesion(entorno.contexto.motor) as s:
        fila = s.get(Propuesta, p["id"])
        fila.vence_en = datetime.now(timezone.utc) - timedelta(seconds=1)
        s.add(fila)
        s.commit()
    assert entorno.cliente.get(f"/propuestas/{p['id']}").json()["estado"] == "vencida"


# ---- historial de órdenes ----

def test_historial_de_ordenes(entorno):
    assert entorno.cliente.get("/ordenes").json() == []
    ahora = datetime.now(timezone.utc)
    with sesion(entorno.contexto.motor) as s:
        s.add_all([OrdenRegistrada(fecha=ahora - timedelta(hours=1), cuenta=CUENTA_PAPER,
                                   accion="BUY", simbolo="SPY", cantidad=10, limite=500.0,
                                   estado="Filled", ejecutadas=10, precio_medio=499.9),
                   OrdenRegistrada(fecha=ahora, cuenta=CUENTA_PAPER, accion="SELL",
                                   simbolo="QQQ", cantidad=3, limite=400.0,
                                   estado="Cancelled")])
        s.commit()
    filas = entorno.cliente.get("/ordenes").json()
    assert [(f["simbolo"], f["estado"]) for f in filas] == [("QQQ", "Cancelled"),
                                                            ("SPY", "Filled")]
    assert filas[1]["precio_medio"] == 499.9
    assert len(entorno.cliente.get("/ordenes?limite=1").json()) == 1


# ---- documentación ----

def test_openapi_documenta_todos_los_endpoints(entorno):
    esquema = entorno.cliente.get("/openapi.json").json()
    rutas = {(m.upper(), p) for p, ops in esquema["paths"].items() for m in ops}
    assert rutas == {
        ("GET", "/estado"), ("POST", "/conexiones/{nombre}/conectar"),
        ("POST", "/conexiones/{nombre}/desconectar"), ("GET", "/cartera"),
        ("POST", "/cartera/exportar"), ("GET", "/precios"), ("POST", "/precios/descargar"),
        ("GET", "/tareas"), ("GET", "/tareas/{id_}"), ("GET", "/reporte"),
        ("POST", "/simulacion"), ("POST", "/backtest"), ("POST", "/propuestas/rebalanceo"),
        ("POST", "/propuestas/copia"), ("GET", "/propuestas"), ("GET", "/propuestas/{id_}"),
        ("GET", "/ordenes")}
    for ruta, ops in esquema["paths"].items():
        for op in ops.values():
            assert op.get("summary"), ruta
    assert entorno.cliente.get("/docs").status_code == 200
