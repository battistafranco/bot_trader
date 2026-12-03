"""Migraciones y caché de precios."""
import pandas as pd
import pytest
from datos import caminata
from sqlalchemy import inspect
from sqlmodel import SQLModel

from app.db import precios as cache
from app.db.sesion import crear_motor, migrar, sesion


@pytest.fixture
def motor(tmp_path):
    url = f"sqlite:///{(tmp_path / 'cache.db').as_posix()}"
    migrar(url)
    m = crear_motor(url)
    yield m
    m.dispose()


def test_migraciones_crean_todas_las_tablas(motor):
    tablas = set(inspect(motor).get_table_names()) - {"alembic_version"}
    assert tablas == set(SQLModel.metadata.tables)
    for nombre, tabla in SQLModel.metadata.tables.items():
        columnas = {c["name"] for c in inspect(motor).get_columns(nombre)}
        assert columnas == set(tabla.columns.keys()), nombre


def test_guardar_y_leer(motor):
    serie = caminata(300, 1)
    with sesion(motor) as s:
        resumen = cache.guardar_serie(s, "SPY", serie, con_id=756733)
        assert (resumen.dias, resumen.desde, resumen.con_id) == (300, serie.index[0].date(),
                                                                 756733)
        leida = cache.leer_series(s, ["SPY", "QQQ"])
    assert list(leida) == ["SPY"]
    pd.testing.assert_series_equal(leida["SPY"], serie, check_freq=False, check_index_type=False)


def test_descarga_corta_empalma_la_historia(motor):
    """Bajar 1 año sobre 15 no borra la historia: la reescala con el nuevo ajuste."""
    larga = caminata(1000, 2)
    corta = larga.iloc[-250:] * 1.01          # un dividendo cambió el ajuste
    with sesion(motor) as s:
        cache.guardar_serie(s, "SPY", larga)
        resumen = cache.guardar_serie(s, "SPY", corta)
        leida = cache.leer_series(s, ["SPY"])["SPY"]
    assert resumen.dias == 1000 and len(leida) == 1000
    pd.testing.assert_series_equal(leida, larga * 1.01, check_freq=False, check_index_type=False,
                                   rtol=1e-12)


def test_descarga_sin_empalme_reemplaza(motor):
    with sesion(motor) as s:
        cache.guardar_serie(s, "SPY", caminata(100, 3, fin="2020-01-31"))
        nueva = caminata(50, 4)
        cache.guardar_serie(s, "SPY", nueva)
        assert len(cache.leer_series(s, ["SPY"])["SPY"]) == 50


def test_faltan_precios(motor):
    with sesion(motor) as s:
        cache.guardar_serie(s, "SPY", caminata(10, 1))
        with pytest.raises(cache.FaltanPrecios) as error:
            cache.requerir_series(s, ["SPY", "VT", "QQQ"])
    assert error.value.faltan == ["QQQ", "VT"]


def test_ultimo_periodo():
    series = {"A": caminata(600, 1), "B": caminata(100, 2)}
    recortadas = cache.ultimo_periodo(series, anios=1)
    fin = series["A"].index[-1]
    assert recortadas["A"].index[0] > fin - pd.DateOffset(years=1)
    assert 250 <= len(recortadas["A"]) <= 262
    assert len(recortadas["B"]) == 100
