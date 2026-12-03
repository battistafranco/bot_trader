# bot-trader

App web local para analizar una cartera de acciones y ETFs en Interactive Brokers (IBKR),
simular cambios y rebalancear una cuenta **paper**, con un chat con Claude que ayuda a
entender los datos pero **nunca envía órdenes**.

Nace de un conjunto de scripts de Python (en [`legacy/`](legacy/)) que se están llevando a
una app con dashboard, backend y login. El plan completo, por fases, está en
[`PLAN.md`](PLAN.md).

## Qué hace

| Función | Descripción |
|---|---|
| Backtest | Seguimiento de tendencia (media de 200 días) vs cartera fija 2/3 vs comprar y mantener, con métricas por tramo. |
| Rebalanceo | Calcula las órdenes para llevar la cuenta paper a la cartera fija objetivo. |
| Copia de cartera | Lee la cartera real (solo lectura) y propone replicarla en paper, con modo espejo. |
| Reporte | Concentración, peso vs riesgo de cada posición y comparación con SPY, VT y QQQ. |
| Simulador | "Qué pasaría si" cambiando pesos, comparado al instante con la cartera actual. |

## Seguridad

- Claude solo lee, simula y crea propuestas; enviar una orden exige confirmación del
  usuario en la app.
- La cuenta real se abre siempre en solo lectura. Solo se envían órdenes a cuentas paper.
- Precio límite, tope por orden, precio reciente, ventas antes que compras y STOP global.
- Todo corre en `127.0.0.1`. Las claves viven en `.env` y nunca llegan al navegador ni al repo.

El detalle está en la sección "Reglas de seguridad" de [`PLAN.md`](PLAN.md).

## Stack

- **Frontend:** Angular 22 con CopilotKit y gráficos.
- **Backend:** Python 3.12, FastAPI, `ib_async`, pandas, SQLModel + SQLite.
- **Agente:** Claude vía AG-UI, con un Copilot Runtime en Node.

## Estado

En desarrollo. Hecho hasta ahora:

- **Fase 0:** la lógica de los scripts pasada a funciones puras en
  [`backend/app/core/`](backend/app/core/), un cliente IBKR simulado
  ([`backend/app/ibkr/fake.py`](backend/app/ibkr/fake.py)) y tests que verifican que `core/`
  da los mismos resultados que los scripts originales.
- **Fase 1:** API REST local con FastAPI: estado de las conexiones con TWS, exportación de
  la cartera real (solo lectura), caché de precios en SQLite con descargas en segundo plano,
  reporte, simulación, backtest, propuestas de rebalanceo y de copia/espejo (sin envío) e
  historial de órdenes.

Lo que sigue (usuarios, dashboard, órdenes y chat) está en [`PLAN.md`](PLAN.md).

## Instalación y tests

Requiere Python 3.12. Los tests no necesitan TWS ni IB Gateway.

```bash
cd backend
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"   # en Linux/macOS: .venv/bin/python
.venv/Scripts/python -m pytest
```

## Levantar la API

```bash
cd backend
.venv/Scripts/python -m app
```

Escucha en `http://127.0.0.1:8000`; la documentación interactiva está en
`http://127.0.0.1:8000/docs`. Para leer datos de IBKR, TWS o IB Gateway tiene que estar
abierto con la API habilitada.

Configuración por variables de entorno (todas opcionales):

| Variable | Por defecto | Qué es |
|---|---|---|
| `BOT_DB_URL` | `sqlite:///./bot_trader.db` | Base de datos |
| `BOT_PUERTO_PAPER` | `7497` | TWS paper (IB Gateway paper: 4002) |
| `BOT_PUERTO_REAL` | `7496` | TWS real (IB Gateway real: 4001), siempre solo lectura |
| `BOT_CLIENT_ID_PAPER` / `BOT_CLIENT_ID_REAL` | `30` / `31` | `clientId` de cada conexión |
| `BOT_CAPITAL` | `100000` | USD que administra el rebalanceo |
| `BOT_PUERTO_API` | `8000` | Puerto de la API |

Flujo típico: `POST /cartera/exportar` → `POST /precios/descargar` (y `GET /tareas/{id}`
hasta que termine) → `GET /reporte`, `POST /simulacion`, `POST /backtest` →
`POST /propuestas/rebalanceo` o `POST /propuestas/copia`.

## Estructura

```
bot-trader/
├─ PLAN.md         plan por fases y reglas de seguridad
├─ legacy/         scripts originales, solo como referencia
└─ backend/
   ├─ app/core/    lógica pura: backtest, rebalanceo, copia, reporte, simulador
   ├─ app/ibkr/    conexión por puerto, pedidos serializados, cliente simulado
   ├─ app/orders/  propuestas de órdenes (confirmación y envío: fase 4)
   ├─ app/db/      modelos, caché de precios y migraciones (Alembic)
   ├─ app/api/     endpoints REST
   └─ tests/
```

## Aviso

Proyecto personal, sin garantías. No es asesoramiento financiero. Probá siempre en una
cuenta paper.
