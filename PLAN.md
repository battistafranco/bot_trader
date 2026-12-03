# Plan: app de trading local con Claude

Pizarra del plan: https://claude.ai/artifact/BAJCjbjEBSUW87Gfg1ahoh

Este archivo es la guía para implementar la app con Claude Code. Trabajá **una fase por
sesión**, en orden. Al terminar una fase, todos sus tests deben pasar y marcá sus casillas.

## Objetivo

Llevar a una app web local lo que hoy hacen estos scripts (en `legacy/`):

| Script | Qué hace |
|---|---|
| `backtest.py` | Tendencia (media de 200 días) vs cartera fija 2/3 vs comprar y mantener |
| `bot_paper.py` | Rebalanceo de la cartera fija en la cuenta paper |
| `copiar_cartera.py` | Exporta la cartera real (solo lectura) y la replica en paper (`--espejo`) |
| `reporte.py` | Concentración, peso vs riesgo, comparación con SPY/VT/QQQ |
| `simulador.py` | "Qué pasaría si" cambiando pesos |

Con un dashboard en Angular, un backend en Python y un chat con Claude vía CopilotKit.
Corre local, para un usuario, pero con login y datos separados por usuario.

## Reglas de seguridad (no negociables)

1. **Claude nunca envía órdenes.** Sus herramientas solo leen, simulan y crean *propuestas*.
   Enviar exige una confirmación del usuario en la pantalla de Órdenes, verificada en el backend
   (propuesta con id, que vence, de un solo uso y ligada al usuario).
2. La conexión a la cuenta **real** (puerto 7496/4001) se abre **siempre** con `readonly=True`.
   El código que envía órdenes rechaza cualquier cuenta que no sea paper (ID que empieza con `D`).
3. Se mantienen los controles actuales: precio límite, tope por orden, precio no más viejo de
   30 minutos, sin órdenes abiertas en el mismo símbolo, ventas antes que compras, STOP global,
   registro de cada orden.
4. Todos los servicios escuchan solo en `127.0.0.1`. `ANTHROPIC_API_KEY` vive solo en `.env`
   del backend y del runtime; nunca llega al navegador ni al repo.
5. Las herramientas de Claude devuelven porcentajes, no montos ni cantidades, salvo que el
   usuario active lo contrario en Ajustes.
6. Cada cambio en el código de órdenes lleva tests con un IBKR simulado.

## Stack

Verificá las versiones al instalar y anotá las que queden en este archivo.

Versiones instaladas (fase 0, `backend/.venv`): Python 3.12.0, pandas 3.1.2, numpy 2.5.5,
ib_async 3.0.0, pytest 9.2.0.
Fase 1: FastAPI 0.165.1, Starlette 1.10.0, Pydantic 2.14.4, uvicorn 0.55.0, SQLModel 0.0.50,
SQLAlchemy 2.1.9, Alembic 1.20.1, httpx 0.29.0 (tests).

- **Frontend:** Angular 22 (standalone, signals, zoneless), `@copilotkit/angular` con el
  `@angular/cdk` de la misma versión mayor, Highcharts con `highcharts-angular`
  (si no es compatible con Angular 22, Chart.js). Highcharts necesita licencia si la app se
  usa más allá de lo personal.
- **Copilot Runtime:** Node 22 + `@copilotkit/runtime`, que reenvía el chat al agente Python.
- **Backend:** Python 3.12, FastAPI, `ib_async`, pandas, numpy, SQLModel + SQLite
  (preparado para Postgres), Alembic, `pyjwt` y `argon2-cffi` para el login.
- **Agente:** Claude con `ag-ui-claude-sdk` (guía "Angular + Claude SDK Python" de CopilotKit).
- **Tests:** pytest (backend), Vitest o el runner por defecto de Angular (frontend).

## Estructura del repositorio

```
bot-trader/
├─ PLAN.md  CLAUDE.md  README.md  .env.example
├─ legacy/                 scripts originales, solo como referencia
├─ backend/
│  ├─ pyproject.toml
│  ├─ app/
│  │  ├─ core/             lógica pura: backtest, rebalanceo, copia, reporte, simulador
│  │  ├─ ibkr/             conexión única, cola de pedidos, cliente simulado para tests
│  │  ├─ orders/           propuestas, confirmación, envío, STOP, registro
│  │  ├─ auth/             usuarios, login, JWT
│  │  ├─ agent/            Claude, herramientas, endpoint AG-UI
│  │  ├─ api/              routers REST
│  │  └─ db/               modelos y migraciones
│  └─ tests/
├─ runtime/                Copilot Runtime (Node)
└─ frontend/               Angular 22
```

## Fase 0: base

- [x] Copiar los scripts a `legacy/` sin cambios.
- [x] Pasar la lógica a `backend/app/core/` como funciones puras: sin `print`, `input`,
      `SystemExit` ni acceso a IBKR. Entran DataFrames y parámetros; salen datos.
- [x] `ibkr/fake.py`: cliente simulado (precios, posiciones, cuentas, órdenes).
- [x] Tests: con datos fijos, los resultados de `core/` coinciden con los scripts originales.
- **Listo cuando:** `pytest` pasa sin TWS abierto.

## Fase 1: API

- [x] `ibkr/`: una conexión por puerto, reconexión, estado (conectado, paper o real),
      `clientId` configurables, pedidos serializados.
- [x] Caché de precios diarios en SQLite; descargas largas como tareas con progreso.
- [x] Endpoints: estado, cartera (exportar desde la real en solo lectura), reporte,
      simulación, backtest, propuestas de rebalanceo y de copia/espejo, historial de órdenes.
- [x] Documentación OpenAPI.
- **Listo cuando:** cada endpoint tiene test con el cliente simulado.

## Fase 2: usuarios

- [ ] Registro deshabilitado por defecto; comando para crear el primer usuario.
- [ ] Login con JWT de vida corta y refresh; contraseñas con argon2.
- [ ] Cada cartera, simulación, propuesta y orden pertenece a un usuario.
- [ ] Configuración de IBKR por usuario (puertos, capital asignado, topes).
- **Listo cuando:** un usuario no puede leer ni confirmar datos de otro (test).

## Fase 3: dashboard

- [ ] Login y guardas de ruta.
- [ ] Inicio: estado de conexión, concentración, comparación con SPY/VT/QQQ.
- [ ] Cartera: peso vs riesgo, correlaciones.
- [ ] Simulador: cambiar pesos y comparar al instante.
- [ ] Backtest: parámetros, curvas y tabla por tramo.
- [ ] Ajustes: puertos, capital, topes, privacidad para Claude.
- **Listo cuando:** todo lo de `legacy/` salvo enviar órdenes se puede hacer desde la app.

## Fase 4: órdenes

- [ ] Flujo propuesta → revisión → confirmación (escribir "SI" o equivalente) → envío a paper.
- [ ] Botón STOP global persistente.
- [ ] Historial con estado, ejecutadas y precio medio.
- [ ] Manejo de cancelaciones: compra fallida sigue con las demás; venta fallida u orden viva frena.
- **Listo cuando:** tests cubren cuenta no paper, propuesta vencida o ajena, STOP activo,
  precio viejo, tope superado y confirmación repetida.

## Fase 5: Claude y CopilotKit

- [ ] Endpoint AG-UI en FastAPI con `ag-ui-claude-sdk`, autenticado con el JWT del usuario.
- [ ] Copilot Runtime en `runtime/` apuntando a ese endpoint.
- [ ] Chat en Angular con `@copilotkit/angular`.
- [ ] Herramientas: `ver_cartera`, `ver_reporte`, `simular_pesos`, `correr_backtest`,
      `proponer_rebalanceo`, `proponer_copia`. Ninguna envía órdenes.
- [ ] Resultados de simulación mostrados como componentes del dashboard dentro del chat.
- [ ] Las propuestas de Claude aparecen en la pantalla de Órdenes para confirmar ahí.
- **Listo cuando:** un test verifica que ninguna herramienta del agente llega a `placeOrder`.

## Fase 6: cierre

- [ ] Un comando levanta backend, runtime y frontend (script o `docker compose`).
- [ ] Logs estructurados sin datos sensibles; errores de IBKR traducidos para el usuario.
- [ ] README con instalación, configuración de TWS y uso.

## Pendiente de decidir

- Highcharts (licencia) o Chart.js si la app se comparte.
- Postgres cuando haya más usuarios.
