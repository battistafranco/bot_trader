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

En desarrollo. Hecho hasta ahora (fase 0):

- La lógica de los scripts pasada a funciones puras en
  [`backend/app/core/`](backend/app/core/).
- Un cliente IBKR simulado ([`backend/app/ibkr/fake.py`](backend/app/ibkr/fake.py)) para
  probar todo sin TWS.
- Tests que verifican que `core/` da los mismos resultados que los scripts originales.

Lo que sigue (API, usuarios, dashboard, órdenes y chat) está en [`PLAN.md`](PLAN.md).

## Correr los tests

Requiere Python 3.12. No hace falta TWS ni IB Gateway.

```bash
cd backend
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"   # en Linux/macOS: .venv/bin/python
.venv/Scripts/python -m pytest
```

## Estructura

```
bot-trader/
├─ PLAN.md         plan por fases y reglas de seguridad
├─ legacy/         scripts originales, solo como referencia
└─ backend/
   ├─ app/core/    lógica pura: backtest, rebalanceo, copia, reporte, simulador
   ├─ app/ibkr/    acceso a IBKR (por ahora, el cliente simulado)
   └─ tests/
```

## Aviso

Proyecto personal, sin garantías. No es asesoramiento financiero. Probá siempre en una
cuenta paper.
