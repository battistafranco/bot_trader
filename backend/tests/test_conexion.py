"""Conexión por puerto: solo lectura, estado, reconexión, clientId y pedidos serializados."""
import threading
import time

import pytest

from app.core.errores import CuentaNoPaper
from app.ibkr.conexion import ConexionIBKR, ErrorIBKR, GestorIBKR
from app.ibkr.fake import FakeIB, api_simulada


@pytest.fixture
def paper():
    return FakeIB(cuentas=["DU111"])


def conexion(clientes, puerto=7497, **kw):
    kw.setdefault("timeout_pedido", 5)
    return ConexionIBKR(api_simulada(clientes), "paper", puerto, kw.pop("client_id", 42), **kw)


def test_puerto_real_siempre_solo_lectura():
    for puerto in (7496, 4001):
        with pytest.raises(CuentaNoPaper):
            ConexionIBKR(api_simulada({}), "real", puerto, 1, readonly=False)


def test_gestor_rechaza_puerto_real_como_paper():
    with pytest.raises(CuentaNoPaper):
        GestorIBKR(api_simulada({}), puerto_paper=7496, puerto_real=4001,
                   client_id_paper=1, client_id_real=2)
    with pytest.raises(ValueError):
        GestorIBKR(api_simulada({}), puerto_paper=7497, puerto_real=7497,
                   client_id_paper=1, client_id_real=2)


def test_gestor_abre_todo_en_solo_lectura():
    real = FakeIB(cuentas=["U1"])
    paper = FakeIB(cuentas=["DU1"])
    g = GestorIBKR(api_simulada({7497: paper, 7496: real}), puerto_paper=7497,
                   puerto_real=7496, client_id_paper=11, client_id_real=12)
    try:
        assert g.paper.conectar().tipo == "paper"
        assert g.real.conectar().tipo == "real"
        assert paper.conexiones == [{"host": "127.0.0.1", "port": 7497, "clientId": 11,
                                     "readonly": True}]
        assert real.conexiones == [{"host": "127.0.0.1", "port": 7496, "clientId": 12,
                                    "readonly": True}]
    finally:
        g.cerrar()


def test_estado_al_conectar(paper):
    c = conexion({7497: paper})
    try:
        assert not c.estado.conectado
        estado = c.conectar()
        assert (estado.conectado, estado.tipo, estado.cuentas) == (True, "paper", ["DU111"])
        c.desconectar()
        assert not c.estado.conectado and not paper.isConnected()
    finally:
        c.cerrar()


def test_cuenta_real_en_conexion_con_escritura_se_cierra():
    real_en_puerto_paper = FakeIB(cuentas=["U999"])
    c = conexion({7497: real_en_puerto_paper}, readonly=False)
    try:
        with pytest.raises(CuentaNoPaper):
            c.conectar()
        assert not real_en_puerto_paper.isConnected()
        assert not c.estado.conectado and "no es paper" in c.estado.error
    finally:
        c.cerrar()


def test_tws_cerrado():
    c = conexion({})
    try:
        with pytest.raises(ErrorIBKR, match="7497"):
            c.conectar()
        assert not c.estado.conectado and c.estado.error
    finally:
        c.cerrar()


def test_reconecta_si_se_corto(paper):
    c = conexion({7497: paper})
    try:
        c.conectar()
        paper.cortar()
        assert not c.comprobar().conectado
        assert c.ejecutar(lambda s: s.ib.managedAccounts()) == ["DU111"]
        assert len(paper.conexiones) == 2 and c.estado.conectado
    finally:
        c.cerrar()


def test_reintenta_una_vez_si_se_cae_durante_el_pedido(paper):
    c = conexion({7497: paper})
    intentos = []

    def pedido(s):
        intentos.append(1)
        if len(intentos) == 1:
            s.ib.cortar()
            raise ConnectionError("se cayó")
        return "ok"

    try:
        assert c.ejecutar(pedido) == "ok"
        assert len(intentos) == 2 and len(paper.conexiones) == 2
    finally:
        c.cerrar()


def test_sin_reintento_para_pedidos_no_repetibles(paper):
    c = conexion({7497: paper})
    intentos = []

    def pedido(_s):
        intentos.append(1)
        raise ConnectionError("se cayó")

    try:
        with pytest.raises(ErrorIBKR):
            c.ejecutar(pedido, reintentar=False)
        assert len(intentos) == 1
    finally:
        c.cerrar()


def test_pedidos_serializados(paper):
    c = conexion({7497: paper})
    activos, maximo, hilos_usados = [0], [0], set()
    cerrojo = threading.Lock()

    def pedido(_s):
        with cerrojo:
            activos[0] += 1
            maximo[0] = max(maximo[0], activos[0])
        hilos_usados.add(threading.current_thread().name)
        time.sleep(0.01)
        with cerrojo:
            activos[0] -= 1
        return True

    try:
        hilos = [threading.Thread(target=c.ejecutar, args=(pedido,)) for _ in range(10)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()
        assert maximo[0] == 1
        assert len(hilos_usados) == 1 and hilos_usados.pop().startswith("ibkr-paper")
    finally:
        c.cerrar()


def test_pedido_que_tarda_demasiado(paper):
    c = conexion({7497: paper}, timeout_pedido=0.1)
    try:
        with pytest.raises(ErrorIBKR, match="tardó"):
            c.ejecutar(lambda _s: time.sleep(0.5))
    finally:
        c.cerrar()


def test_conexion_cerrada(paper):
    c = conexion({7497: paper})
    c.cerrar()
    with pytest.raises(ErrorIBKR):
        c.ejecutar(lambda _s: None)
