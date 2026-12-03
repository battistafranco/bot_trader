from app.config import Config


def test_valores_por_defecto():
    c = Config.desde_entorno({})
    assert (c.puerto_paper, c.puerto_real, c.client_id_paper, c.client_id_real) == \
        (7497, 7496, 30, 31)
    assert c.referencias == ("SPY", "VT", "QQQ")


def test_lee_variables_de_entorno():
    c = Config.desde_entorno({"BOT_PUERTO_PAPER": "4002", "BOT_CLIENT_ID_REAL": "77",
                              "BOT_CAPITAL": "50000.5", "BOT_REFERENCIAS": "spy, acwi",
                              "BOT_DB_URL": "sqlite:///x.db", "OTRA": "1"})
    assert (c.puerto_paper, c.client_id_real, c.capital, c.db_url) == \
        (4002, 77, 50000.5, "sqlite:///x.db")
    assert c.referencias == ("SPY", "ACWI")
