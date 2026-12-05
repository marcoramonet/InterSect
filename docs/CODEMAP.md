# InterSect · Codemap

Mapa del proyecto a nivel de archivo y función. Complementa a `README.md` (uso/operación); este documento
describe **qué hay en cada archivo y cómo se conectan las piezas**.

---

## 1. Resumen

InterSect es un prototipo de visualización de datos (ver `Especificaciones.txt`) compuesto por cuatro contenedores:

| Servicio | Tecnología | Puerto | Rol |
|---|---|---|---|
| `db` | MySQL 8.4 | 3306 (interno) | Almacena indicadores y observaciones diarias; una base de datos por fuente. |
| `api` | FastAPI + APScheduler + SQLAlchemy | 8000 | Ingesta (backfill histórico + polling periódico) desde proveedores externos y expone REST (incluye proxy al modelo). |
| `modelo` | FastAPI + APScheduler + scikit-learn + arch | 8001 (interno) | Servicio de inferencia: carga `modelos/PRODUCCION`, pronostica y guarda en `forecasts`. |
| `app` | Dash + Plotly | 8050 | Dashboard interactivo; **solo habla con la API**, nunca con MySQL ni con `modelo`. |

Caso de uso: explorar correlaciones (Pearson, matriz y móvil) entre 11 acciones del Dow Jones desde 2018,
con una franja de cotizaciones "en vivo", un "microscopio" de muestras por poll y ejes múltiples por unidad.

---

## 2. Arquitectura

```
                 ┌──────────────────────────────────────────────────────────────────┐
                 │  Proveedores externos                                            │
                 │  yfinance · Polygon (5 req/min) · Finnhub (60 req/min) · OpenBB  │
                 └────────────┬─────────────────────────────────────────────────────┘
                              │ fetch_daily() → list[Bar]
                              ▼
┌─────────────┐   SQLAlchemy ┌─────────────────────────────┐  HTTP/JSON  ┌─────────────────┐
│ db (MySQL)  │◄────────────►│ api (FastAPI, :8000)        │◄───────────►│ app (Dash, :8050)│
│ intersect   │  (pymysql)   │ • APScheduler: backfill +   │  requests   │ • dcc.Interval  │
│ intersect_  │              │   poll por fuente           │             │   cada REFRESH_ │
│   finnhub   │              │ • /series /correlation/...  │             │   SECONDS       │
│ intersect_  │              │ • /quotes /ticks /status    │             │ • Plotly figs   │
│   openbb    │              │ • estado en memoria (ticks) │             │                 │
└─────────────┘              └─────────────────────────────┘             └─────────────────┘
      ▲ healthcheck: mysqladmin ping     ▲ healthcheck: GET /health
      └── depends_on (service_healthy) ──┘── depends_on (service_healthy) ──┘

Red: intersect-net   ·   Volumen: db_data (/var/lib/mysql)   ·   Init SQL: ./db/init → /docker-entrypoint-initdb.d
```

Definido en `compose.yaml`. `api` recibe `.env` completo (`env_file`) más `DB_HOST=db` y `MODEL_URL=http://modelo:8001`;
`app` solo recibe `API_URL=http://api:8000`, `REFRESH_SECONDS` y `LOG_LEVEL`.

Servicio `modelo` (sin puerto público): `.env` + `DB_HOST=db`; monta `./data` (solo lectura, para el PCE) y `./modelos`
(artefactos). Lee las últimas sesiones de la BD `intersect` (yfinance) y escribe la tabla `forecasts` en esa misma base.
`api` lo consulta en `/forecast`, `/model` y `/monitoring`; el healthcheck de `api` no depende de él.

---

## 3. Árbol de archivos comentado

```
InterSect/
├── compose.yaml                 Orquestación de db / api / app (red, volumen, healthchecks).
├── Makefile                     Atajos: run, logs, test, lint, dev-api, dev-app, fix-db-grants, reset-db…
├── README.md                    Guía de uso, comandos, fuentes de datos y troubleshooting.
├── Especificaciones.txt         Enunciado académico del proyecto.
├── example.py                   Prototipo LEGADO (Dash + mysql.connector, dashboard agrícola). No lo usa compose.
├── .env.example                 Plantilla de variables de entorno.   ⚠ contiene una FINNHUB_API_KEY aparente.
├── .env                         Variables reales (ignorado por git).
├── .gitignore                   .env, .venv, __pycache__, caches de pytest/ruff.
├── .devin/config.local.json     Permisos del agente Devin (exec: touch, cat, wc).
├── .vscode/settings.json        autoSave onFocusChange.
│
├── db/
│   └── init/                    Solo se ejecuta al crear el volumen MySQL por primera vez.
│       ├── 000_databases.sh                 Crea intersect_openbb / intersect_finnhub y da GRANT al usuario.
│       ├── 000_databases_existing_volume.sql Versión manual para volúmenes antiguos (make fix-db-grants).
│       └── 001_schema.sql                   Tablas indicators/observations + 11 tickers (solo BD principal).
│
├── api/                         Servicio FastAPI (paquete `api`, gestionado con uv).
│   ├── Dockerfile               python:3.12-slim + uv sync; `openbb.build()`; CMD uvicorn api.main:app.
│   ├── pyproject.toml           Dependencias, pytest (pythonpath=src), ruff (E,F,I,UP; 100 cols).
│   ├── uv.lock
│   ├── src/api/
│   │   ├── main.py              App FastAPI + lifespan (logging, scheduler).
│   │   ├── fetch_data.py        CLI `make data`: backfill por fuente sin servidor + export CSV a data/raw; inflación BEA (`--sources bea`).
│   │   ├── config.py            Settings (pydantic-settings) desde entorno.
│   │   ├── db.py                get_engine(database) cacheado por nombre de BD.
│   │   ├── logging_setup.py     loguru como sink único; intercepta logging stdlib/uvicorn.
│   │   ├── repository.py        Capa de acceso a datos (Repository).
│   │   ├── schemas.py           Modelos Pydantic de respuesta.
│   │   ├── providers/           Adaptadores a proveedores externos → list[Bar].
│   │   │   ├── base.py              Bar (dataclass) y DataProvider (ABC).
│   │   │   ├── yfinance_provider.py YFinanceProvider + frame_to_bars.
│   │   │   ├── polygon_provider.py  PolygonProvider (grouped daily, rate limited).
│   │   │   ├── finnhub_provider.py  FinnhubProvider (quote() → barra de hoy).
│   │   │   ├── openbb_provider.py   OpenBBProvider (provider configurable) + frame_to_bars.
│   │   │   ├── bea_provider.py      BeaClient: índice de precios PCE mensual (inflación USD) desde apps.bea.gov.
│   │   │   └── rate_limiter.py      RateLimiter thread-safe (req/min).
│   │   ├── sources/             Registro de fuentes (una BD + providers por fuente).
│   │   │   ├── base.py              SourceSpec.
│   │   │   ├── registry.py          build_specs, SourceRegistry, get_registry.
│   │   │   └── schema.py            ensure_schema (DDL + SEED idempotentes).
│   │   ├── services/
│   │   │   ├── ingestion.py         IngestionService (run_backfill, poll_recent).
│   │   │   ├── scheduler.py         build_ingestions, start_scheduler.
│   │   │   ├── correlation.py       prepare, correlation_matrix, rolling_correlation.
│   │   │   └── pollstate.py         Estado en memoria: último poll y ticks por fuente/símbolo.
│   │   └── routers/
│   │       ├── deps.py              get_repo (?source=), parse_symbols.
│   │       ├── health.py            /health /status /quotes /sources /ticks.
│   │       ├── series.py            /indicators /series /correlation/matrix /correlation/rolling.
│   │       └── forecast.py          Proxy a MODEL_URL: /forecast /model /monitoring (503 si el modelo no responde).
│   └── tests/
│       ├── test_core.py         correlación, rolling, RateLimiter, frame_to_bars (yfinance).
│       ├── test_sources.py      registry, enrutado a BD por fuente, frame_to_bars (openbb), quote→Bar (finnhub).
│       └── test_forecast_proxy.py  Reenvío de parámetros y propagación de errores del servicio de modelo.
│
├── validacion/                  Validación de datos (proyecto uv aparte: pandas, pandera, loguru).
│   ├── validar_datos.py         `make validate`: esquema pandera (errores) + avisos + comparación entre fuentes → data/validacion/reporte.json.
│   └── tests/test_validar_datos.py  Cada regla de error/aviso con datos sintéticos.
├── limpieza/                    Limpieza e imputación (proyecto uv: pandas, pandas_market_calendars, loguru).
│   ├── limpiar_datos.py         `make clean-data`: data/raw → data/interim; calendario NYSE + promedio iterativo.
│   └── tests/test_limpiar_datos.py  Fórmula de imputación, bordes, feriados, flujo completo.
├── EDA/                         Análisis exploratorio (proyecto uv: pandas, scipy, statsmodels, matplotlib, jupyter).
│   ├── eda_utils.py             Carga de data/interim en USD reales (deflactor PCE diario), rendimientos log, estilo y gráficas.
│   ├── 00…06_*.ipynb            Inflación, perfil, rendimientos, estacionariedad, estacionalidad, correlaciones, conclusiones.
│   └── reportes/                HTML generado por `make eda` (ignorado por git).
├── modelo/                      Entrenamiento + servicio de inferencia (paquete `modelo`, uv; ver §5bis).
│   ├── Dockerfile               python:3.12-slim + uv; CMD uvicorn modelo.servicio:app :8001. También corre `make train`.
│   ├── src/modelo/
│   │   ├── config.py            Settings: DB_*, DATA_DIR, MODELOS_DIR, HORIZONTES=5, INICIO_VALIDACION=2010, INICIO_HOLDOUT, GARCH_ANIOS…
│   │   ├── datos.py             PCE mensual → diario (interpolado/extrapolado), deflactar, carga CSV (train) y MySQL (servicio).
│   │   ├── features.py          construir (features con info ≤ t), agregar_objetivos (y_h, rv_h), matriz (symbol categórico estable).
│   │   ├── modelos.py           Centro: RW, Media, AR1, Boosting. Volatilidad: Vol21, HAR, GARCH(1,1)-t, BoostingVol.
│   │   ├── validacion.py        folds anuales, purgar, evaluar_fold, metricas, campeones, calibrar, cobertura, por_emisora.
│   │   ├── registro.py          Artefacto; guardar/cargar modelos/<version>/; promover → modelos/PRODUCCION.
│   │   ├── entrenar.py          CLI `make train`: walk-forward → campeones → holdout → compuertas → ajuste final → registro.
│   │   ├── pronostico.py        pronosticar: μ, σ, cuantiles calibrados → precios nominales a h = 1..5 sesiones NYSE.
│   │   ├── bd.py                Tabla `forecasts` (DDL, upsert) y monitoreo (holdout y en vivo).
│   │   └── servicio.py          FastAPI + APScheduler: ciclo de inferencia; /health /model /forecast /monitoring.
│   └── tests/                   Sin fuga, alineación de objetivos, purga, GARCH fijo, calibración, registro, NYSE, monitoreo.
├── modelos/                     Artefactos de `make train` (ignorado por git) + puntero PRODUCCION.
│
└── app/                         Dashboard Dash (paquete `app`, gestionado con uv).
    ├── Dockerfile               python:3.12-slim + uv sync; CMD gunicorn app.main:server (2 workers).
    ├── pyproject.toml           dash, plotly, pandas, requests, gunicorn, loguru.
    ├── uv.lock
    ├── src/app/
    │   ├── main.py              create_app(): layout + callbacks; expone `server` para gunicorn.
    │   ├── config.py            SETTINGS (API_URL, REFRESH_SECONDS, LOG_LEVEL, first_year=2018).
    │   ├── logging_setup.py     Igual que en api (loguru + InterceptHandler).
    │   ├── api_client.py        Funciones fetch_* → endpoints de la API (único camino a datos).
    │   ├── layout.py            build_root (dcc.Location + page-content), build_layout (dashboard, /) y
    │   │                        build_forecast_page (/pronostico, abierta en ventana nueva desde el botón open-forecast).
    │   ├── callbacks.py         Toda la lógica reactiva: render_page (enrutado por URL) + callbacks de cada página.
    │   ├── figures.py           Constructores de figuras Plotly.
    │   ├── axes.py              Estilos por unidad y asignación de ejes Y múltiples.
    │   ├── indicator_info.py    Industria/descripción estática por ticker (panel lateral).
    │   └── assets/style.css     Tema oscuro; clases .btn .card .tag .quote .micro-* y overrides de Dash.
    └── tests/
        ├── test_axes.py         assign_axes, build_axis_layout, year_window, timeline 2 unidades, apply_relayout.
        ├── test_indicator_info.py  Todos los símbolos semilla tienen info; fallback.
        ├── test_forecast_figures.py  Cono de pronóstico, figura de monitoreo y tarjeta del modelo.
        └── test_pages.py        Enrutado, dashboard sin cambios + enlace, callbacks por página, tabla de pronósticos.
```

---

## 4. Servicio `api`

### 4.1 Arranque y configuración

| Archivo | Símbolo | Descripción |
|---|---|---|
| `main.py` | `lifespan(app)` | Al arrancar: `setup_logging` → `start_scheduler(settings)`. Al apagar: `scheduler.shutdown(wait=False)`. |
| `main.py` | `app` | `FastAPI(title="InterSect API")` con routers `health` y `series`. |
| `config.py` | `Settings` | Campos: `db_host/port/name/user/password`, `db_name_openbb`, `db_name_finnhub`, `db_name_polygon`, `polygon_api_key`, `polygon_requests_per_minute` (5), `finnhub_api_key`, `finnhub_requests_per_minute` (60), `poll_interval_seconds` (300), `polygon_lookback_days` (5), `openbb_provider` (yfinance), `openbb_api_key`, `default_source` (yfinance), `backfill_start` (2018-01-01), `log_level`. |
| `config.py` | `Settings.url_for(database)` / `database_url` | URL `mysql+pymysql://user:pass@host:port/db`. |
| `config.py` | `get_settings()` | Singleton con `lru_cache`. |
| `db.py` | `get_engine(database=None)` | Un `Engine` por nombre de BD (`lru_cache`), `pool_pre_ping`, `pool_recycle=1800`. |
| `logging_setup.py` | `InterceptHandler`, `setup_logging(level)` | Redirige `logging` stdlib (uvicorn, sqlalchemy, yfinance) a loguru. |

### 4.2 Acceso a datos — `repository.py`

`observations` se declara como `Table` SQLAlchemy (para el upsert); el resto son consultas `text()`.

| Método de `Repository` | Devuelve | Usado por |
|---|---|---|
| `list_indicators()` | `[{id, symbol, name, unit, kind}]` ordenado por símbolo | `/indicators`, ingestión, `upsert_bars` |
| `upsert_bars(bars)` | nº filas escritas; `INSERT … ON DUPLICATE KEY UPDATE value, volume, source` | `IngestionService` |
| `coverage()` | `{symbol: (min_ts, max_ts)}` | `run_backfill` (decide faltantes/estancados) |
| `status()` | `{"sources": {src: {rows, latest}}, "latest"}` | `/status` |
| `latest_quotes(symbols)` | último precio, anterior, `change_pct`, `ts` por símbolo | `/quotes` |
| `wide_series(symbols, start, end)` | `DataFrame` ancho (índice fecha, columna por símbolo) | `/series`, `/correlation/*` |
| `export_long()` | `DataFrame` largo (symbol, ts, value, volume, source) | `fetch_data` (CSV) |

### 4.3 Esquemas de respuesta — `schemas.py`

`Indicator{symbol,name,unit,kind}` · `Series{symbol,name,unit,ts[],values[]}` · `MatrixOut{symbols[],matrix[][]}` · `RollingOut{ts[],values[]}`.

### 4.4 Proveedores — `providers/`

Contrato común: `DataProvider.fetch_daily(symbols, start, end) -> list[Bar]`, con `Bar(symbol, ts, value, volume, source)`.

| Clase | `name` | Estrategia | Límite / clave |
|---|---|---|---|
| `YFinanceProvider` | `yfinance` | `yf.download` en lote (`auto_adjust=False`) → `frame_to_bars` (tolera MultiIndex y NaN). | Sin clave. Backfill principal. |
| `PolygonProvider` | `polygon` | Itera días hábiles; `get_grouped_daily_aggs(day, adjusted=True)` filtrado a símbolos deseados (`_grouped`). Días fallidos se omiten. | `RateLimiter` 5 req/min; `POLYGON_API_KEY`. |
| `FinnhubProvider` | `finnhub` | Ignora el rango; `client.quote(sym)` por símbolo → una barra con la fecha NY del campo `t` (`_quote`). | `RateLimiter` 60 req/min; `FINNHUB_API_KEY`. |
| `OpenBBProvider` | `openbb` | Import perezoso de `openbb.obb` (`_client`), inyecta credencial `<provider>_api_key`; `obb.equity.price.historical` por símbolo → `frame_to_bars` (columnas `close`/`volume`). | `OPENBB_PROVIDER`, `OPENBB_API_KEY` opcional. |
| `RateLimiter(per_minute)` | — | `wait()` bloquea hasta el siguiente slot (`60/per_minute` s); `clock`/`sleep` inyectables para tests. | — |

### 4.5 Fuentes — `sources/`

| Símbolo | Descripción |
|---|---|
| `SourceSpec(name, label, database, backfill, realtime=None)` | Dataclass inmutable: una fuente = una BD + provider histórico + provider de polling opcional. |
| `build_specs(settings)` | Construye el catálogo (tabla abajo). Un solo proveedor por fuente (nunca se mezclan); Polygon/Finnhub no se registran si no hay clave. |
| `SourceRegistry(specs, default)` | `get(name)`, `all()`, `repository(name)` → `Repository(get_engine(spec.database))`. |
| `get_registry()` | Singleton cacheado desde `Settings`. |
| `schema.ensure_schema(engine)` | Ejecuta `DDL` (indicators, observations) e `INSERT IGNORE` de `SEED` (11 tickers) — idempotente, se corre por cada BD al arrancar. |

**Catálogo de fuentes** (`?source=` en todos los endpoints; default `DEFAULT_SOURCE`):

| name | label | Base de datos | Backfill | Realtime (poll) | Requiere |
|---|---|---|---|---|---|
| `yfinance` | Yahoo Finance | `DB_NAME` (`intersect`) | `YFinanceProvider` (`period="max"`) | `YFinanceProvider` | — |
| `polygon` | Polygon | `DB_NAME_POLYGON` (`intersect_polygon`) | `PolygonProvider` (Aggregates, ~2 años en plan gratuito) | `PolygonProvider` (grouped daily) | `POLYGON_API_KEY` |
| `finnhub` | Finnhub | `DB_NAME_FINNHUB` | `FinnhubProvider` (`/stock/candle`; 403 en plan gratuito → sin historia) | `FinnhubProvider` (quote) | `FINNHUB_API_KEY` |
| `openbb` | OpenBB (`<provider>`) | `DB_NAME_OPENBB` | `OpenBBProvider` | `OpenBBProvider` | clave según provider |

### 4.6 Servicios — `services/`

| Archivo | Símbolo | Descripción |
|---|---|---|
| `ingestion.py` | `IngestionService(repo, backfill, realtime, backfill_start, lookback_days, name)` | Orquesta ingesta hacia un `Repository`. |
| | `run_backfill()` | Calcula `missing` (sin datos o inicio > `start+7d`) y `stale` (último dato < ayer); descarga en lote con el provider de backfill y hace `upsert_bars`. Idempotente. |
| | `poll_recent()` | Si hay provider realtime: trae `[hoy-lookback, hoy]`, `upsert_bars`, registra el último valor por símbolo con `record_tick` y `mark_polled`. |
| `scheduler.py` | `build_ingestions(settings)` | Por cada `SourceSpec`: `ensure_schema` en su BD y crea un `IngestionService`. Avisa si no hay polling. |
| | `start_scheduler(settings)` | `BackgroundScheduler`; por fuente: job `backfill-<name>` (una vez) y `poll-<name>` cada `POLL_INTERVAL_SECONDS` (`max_instances=1`, `coalesce=True`). |
| `correlation.py` | `prepare(df, mode)` | `returns` → `pct_change()`; `prices` → sin cambios. |
| | `correlation_matrix(df, mode)` | `prepare(...).corr("pearson")`. |
| | `rolling_correlation(df, a, b, window, mode)` | Correlación móvil de Pearson entre dos columnas. |
| `pollstate.py` | `mark_polled(source)` / `last_polled(source)` | Dict en memoria con el último poll UTC por fuente. |
| | `record_tick(source, symbol, value)` / `get_ticks(source, symbol, minutes)` | `deque(maxlen=2000)` por `(source, symbol)`; se pierde al reiniciar la API. |

### 4.7 Endpoints — `routers/`

Dependencias (`deps.py`): `get_repo(source)` resuelve `?source=` (422 si desconocida) → `Repository` de esa BD;
`parse_symbols(symbols)` convierte `"A,B,C"` en lista en mayúsculas.

| Método y ruta | Archivo | Parámetros | Respuesta | Lógica |
|---|---|---|---|---|
| `GET /health` | `health.py` | — | `{"status":"ok"}` | Liveness para el healthcheck de Docker. |
| `GET /status` | `health.py` | `source?` | `repo.status()` + `last_poll` | Frescura de datos para la barra de estado. |
| `GET /quotes` | `health.py` | `symbols?`, `source?` | `[{symbol,name,unit,ts,price,prev,change_pct}]` | `repo.latest_quotes`. |
| `GET /sources` | `health.py` | — | `{default, sources:[{name,label}]}` | Alimenta el selector de fuente. |
| `GET /ticks` | `health.py` | `symbol`, `minutes?`, `source?` | `{symbol, t[], v[]}` | Muestras en vivo de `pollstate`. |
| `GET /indicators` | `series.py` | `source?` | `list[Indicator]` | `repo.list_indicators`. |
| `GET /series` | `series.py` | `symbols`, `start?`, `end?`, `source?` | `list[Series]` | `repo.wide_series` → una serie por símbolo (sin NaN). |
| `GET /correlation/matrix` | `series.py` | `symbols`, `start?`, `end?`, `mode=returns\|prices`, `source?` | `MatrixOut` | `correlation.correlation_matrix`; NaN → `null`. |
| `GET /correlation/rolling` | `series.py` | `a`, `b`, `window=60 (5–500)`, `start?`, `end?`, `mode`, `source?` | `RollingOut` | `correlation.rolling_correlation`. |
| `GET /forecast` | `forecast.py` | `symbol` | `{symbol, version, ts_origen, precio_base, puntos[h, ts_objetivo, mu, sigma, centro, lo80, hi80, lo95, hi95], historia}` | Proxy a `modelo`. |
| `GET /model` | `forecast.py` | — | `{version, metadata, metricas}` | Proxy; 503 "ejecuta make train" sin modelo en producción. |
| `GET /monitoring` | `forecast.py` | `symbol?`, `h=1` | `{offline (holdout), online (forecasts vs realizado)}` | Proxy; cobertura móvil (20) y MAE vs RW. |

Docs interactivas: `http://localhost:8000/docs`.

---

## 5. Servicio `app` (Dash)

### 5.1 Arranque y cliente HTTP

| Archivo | Símbolo | Descripción |
|---|---|---|
| `main.py` | `create_app()` | `setup_logging` → `Dash(__name__, title="InterSect")` → `build_layout()` → `register_callbacks(app)`. |
| `main.py` | `app`, `server` | `server = app.server` es el WSGI que usa gunicorn. `__main__` corre en `0.0.0.0:8050`. |
| `config.py` | `Settings` / `SETTINGS` | `api_url` (`API_URL`, default `http://localhost:8000`), `refresh_seconds` (`REFRESH_SECONDS`, default **5**; compose fija 1), `log_level`, `first_year=2018`. |
| `api_client.py` | `_get(path, **params)` | `requests.get` con timeout 15 s, descarta params `None`, `raise_for_status`. |

| Función de `api_client` | Endpoint | Devuelve |
|---|---|---|
| `fetch_sources()` | `/sources` | dict |
| `fetch_indicators(source)` | `/indicators` | `list[dict]` |
| `fetch_series(symbols, start, end, source)` | `/series` | `list[dict]` |
| `fetch_matrix(symbols, start, end, mode, source)` | `/correlation/matrix` | `pd.DataFrame` etiquetado |
| `fetch_rolling(a, b, window, start, end, mode, source)` | `/correlation/rolling` | dict |
| `fetch_quotes(symbols, source)` | `/quotes` | `list[dict]` |
| `fetch_ticks(symbol, minutes, source)` | `/ticks` | dict |
| `fetch_status(source)` | `/status` | dict, `{}` si la API no responde |

### 5.2 Layout — `layout.py` (`build_layout()`)

Página de dos columnas: `indicator-panel` (sidebar sticky) + `main`. Ids de componentes:

| Id | Componente | Función |
|---|---|---|
| `source` | `RadioItems` | Fuente de datos (opciones vía callback). |
| `symbols` | `Dropdown multi` | Indicadores seleccionados. |
| `year-start`, `year-end` | `Input number` | Ventana de años (1990–2100, debounce). |
| `mode` | `RadioItems` | `returns` / `prices` para la correlación. |
| `quotes` | `Div` | Franja de cotizaciones. |
| `pin-latest` | `Button` | Fijar la línea de tiempo a datos recientes. |
| `view-mode` | `RadioItems` | `price` / `pct` en la línea de tiempo. |
| `timeline` | `Graph` | Series multi-eje. |
| `micro-symbol`, `micro-window`, `micro-view`, `micro-zoom` | Dropdown / RadioItems / Slider | Controles del microscopio. |
| `micro-readout`, `microscope` | `Div`, `Graph` | Lectura y gráfica en vivo. |
| `heatmap` | `Graph` | Matriz de correlación. |
| `rolling-a`, `rolling-b`, `window` | Dropdown ×2, Input | Par y ventana de la correlación móvil. |
| `rolling` | `Graph` | Correlación móvil. |
| `status` | `P` | Barra de estado. |
| `tick` | `Interval` | Reloj: `REFRESH_SECONDS * 1000` ms. |

### 5.3 Callbacks — `callbacks.py` (`register_callbacks(app)`)

Helpers: `fmt_poll(iso)` ("HH:MM:SS (hace Ns)"), `year_window(y0, y1)` → `("YYYY-01-01","YYYY-12-31")`, `LIVE_SOURCES = {"finnhub"}`.

| Callback | Inputs (→ State) | Outputs | Datos |
|---|---|---|---|
| `populate_sources` | `tick` (→ `source.value`) | `source.options/value` | `fetch_sources` (solo si aún no hay valor) |
| `populate_controls` | `tick`, `source` (→ `symbols.value`) | `symbols`, `rolling-a`, `rolling-b` options/value | `fetch_indicators`; defaults: 4 primeros, A=1º, B=2º |
| `update_timeline` | `symbols`, `year-*`, `tick`, `pin-latest`, `source`, `view-mode` (→ `timeline.relayoutData`) | `timeline.figure` | `fetch_series`; en tick devuelve `Patch` (solo x/y); `pin_to_latest` si está fijado |
| `update_pin_button` | `pin-latest.n_clicks` | `children`, `className` | — |
| `update_heatmap` | `symbols`, `year-*`, `mode`, `tick`, `source` | `heatmap.figure` | `fetch_matrix` → `correlation_heatmap` |
| `update_rolling` | `rolling-a/b`, `window`, `year-*`, `mode`, `tick`, `source` | `rolling.figure` | `fetch_rolling` → `rolling_figure` |
| `update_indicator_panel` | `symbols` (→ `source`) | `indicator-panel.children` | `fetch_indicators` + `info_for` → tarjetas `.card` |
| `update_status` | `tick`, `source` | `status.children` | `fetch_status` |
| `update_quotes` | `tick`, `symbols`, `source` | `quotes.children` | `fetch_quotes` → tarjetas `.quote` (up/down/flat) |
| `populate_micro` | `source` (→ `micro-symbol.value`) | `micro-symbol.options/value` | `fetch_indicators` |
| `update_microscope` | `tick`, `micro-*`, `source` | `micro-readout.children`, `microscope.figure` | `fetch_ticks` → `microscope_figure` |
| `auto_pin` | `source` | `pin-latest.n_clicks` | 1 si la fuente ∈ `LIVE_SOURCES`, si no 0 |

### 5.4 Figuras y ejes

| Archivo | Función | Descripción |
|---|---|---|
| `figures.py` | `BASE`, `GRID`, `DIVERGING` | Tema `plotly_dark` transparente; escala divergente rojo–azul. |
| | `empty_figure(message, uirevision)` | Figura vacía con anotación centrada. |
| | `apply_relayout(fig, relayout)` | Reaplica rangos de zoom desde `relayoutData`. |
| | `pin_to_latest(fig, relayout, default_days=90)` | Desplaza el eje X para terminar en el último dato, conservando el ancho del zoom. |
| | `to_pct(values)` | % de cambio respecto al primer valor válido. |
| | `timeline_figure(series, view)` | Un `Scatter` por serie; un eje Y por unidad (o `%`), usando `axes`. |
| | `correlation_heatmap(matrix, mode, revision)` | `Heatmap` −1…1 con valores anotados. |
| | `rolling_figure(a, b, window, data, revision)` | Línea ρ en [−1.05, 1.05] con hline en 0. |
| | `microscope_figure(symbol, data, zoom, revision, view)` | Escalera `hv` de muestras en vivo; rango Y estrechado por `zoom`. |
| `axes.py` | `UNIT_STYLES`, `DEFAULT_STYLE`, `SERIES_PALETTE`, `AXIS_GAP` | Registro de estilos por unidad (USD, %, MXN, EUR). **Aquí se agregan unidades nuevas.** |
| | `style_for(unit)` | Estilo con fallback. |
| | `assign_axes(units)` | `{unidad: índice 1..n}` en orden de aparición. |
| | `build_axis_layout(axes)` | `yaxis`, `yaxis2`… alternando izquierda/derecha; devuelve también el `domain` del eje X. |
| `indicator_info.py` | `INDICATOR_INFO`, `info_for(symbol)` | Industria y descripción (español) por ticker; fallback "N/D". |

---

## 5bis. Modelo (`modelo/`)

**Objetivo:** precio a h = 1..5 sesiones con banda 80/95%. Se modela el rendimiento log **real** (deflactado con PCE):
centro μ_h (rendimiento esperado) + ancho σ_h (volatilidad); intervalos μ + σ·q con cuantiles q **calibrados**
empíricamente en el walk-forward; precio nominal = P_t · exp(μ + σq + h·π), con π la inflación esperada por sesión.

**Entrenamiento (`make train`):** walk-forward con ventana expansiva y reentrenamiento anual (folds 2010…, purgados para
que ningún objetivo cruce el corte) → campeón de centro por Theil's U vs RW (RW si nadie baja de 1) y de volatilidad
por QLIKE vs Vol21 → holdout final (desde `INICIO_HOLDOUT`) → compuertas (cobertura 95% ± 5 pp; volatilidad ≤ Vol21) →
ajuste final con todo el panel → `modelos/<AAAAMMDD-HHMMSS>-<git sha>/` (`modelos.joblib`, `calibracion.json`,
`metricas.json`, `metadata.json` con hash de datos y versiones, `holdout.csv`, `reporte.md`) → `PRODUCCION` si pasa
(o `TRAIN_ARGS=--force`).

**Servicio:** cada `FORECAST_INTERVAL_SECONDS` (900): recarga si cambió `PRODUCCION`, lee ~6 años de MySQL, construye
features con el mismo código del entrenamiento, pronostica y hace upsert en `forecasts`.

---

## 6. Base de datos

Tres bases en la misma instancia MySQL, con el **mismo esquema** (creado por `001_schema.sql` en la principal y por
`ensure_schema` en todas al arrancar la API):

```
indicators                              observations
──────────────────────────              ─────────────────────────────────────────
id        INT UNSIGNED PK AI            indicator_id  INT UNSIGNED  ─┐ PK compuesta
symbol    VARCHAR(32) UNIQUE            ts            DATE          ─┘ FK → indicators.id
name      VARCHAR(128)                  value         DOUBLE   (cierre ajustado por splits)
unit      VARCHAR(16)   → eje Y en app  volume        BIGINT NULL
kind      VARCHAR(32)                   source        VARCHAR(16) (yfinance|polygon|finnhub|openbb)
```

Semilla (11 tickers, `unit='USD'`, `kind='stock'`): IBM, JPM, JNJ, HD, KO, XOM, CAT, DIS, LIN, PLD, NEE.

Tabla `forecasts` (solo en `intersect`, creada por el servicio `modelo`): PK `(symbol, ts_origen, h, version)`;
`ts_objetivo`, `precio_base`, `mu`, `sigma` (rendimiento log real), `centro`, `lo80`, `hi80`, `lo95`, `hi95` (precio nominal),
`creado`. Es la bitácora para el monitoreo en vivo.

Scripts `db/init/` (solo en volumen nuevo, orden alfabético): `000_databases.sh` crea las BDs secundarias y
permisos; `001_schema.sql` tablas + semilla en `MYSQL_DATABASE`. Para volúmenes previos a multi-fuente:
`make fix-db-grants` ejecuta `000_databases_existing_volume.sql`.

---

## 7. Flujo de datos

**(a) Arranque de `api`**
`main.lifespan` → `start_scheduler` → `build_ingestions`: por cada fuente `ensure_schema(BD)` y job `backfill-<src>`
→ `IngestionService.run_backfill` → `<provider>.fetch_history` (sin datos: todo el historial) / `fetch_daily` (rezagados) → `Repository.upsert_bars`.

**(b) Polling** (cada `POLL_INTERVAL_SECONDS`)
`poll_recent` → provider de la misma fuente (`yfinance` / `Polygon` / `Finnhub` / `OpenBB`) → `upsert_bars` (actualiza barras recientes)
→ `pollstate.record_tick` (muestra en memoria por símbolo) → `pollstate.mark_polled`.

**(c) Dashboard** (cada `REFRESH_SECONDS`)
`dcc.Interval#tick` → callbacks → `api_client.fetch_*` → `GET /series | /correlation/* | /quotes | /ticks | /status?source=`
→ `Repository` / `pollstate` → JSON → `figures.*` → `dcc.Graph`.

**(d) Modelo** — `make data → make clean-data → make train` (offline) → `modelos/PRODUCCION`; en línea, `modelo.servicio.ciclo`
→ `forecasts`; la página `/pronostico` (`dcc.Interval#fc-tick`, 60 s) → `GET /forecast | /model | /monitoring` (api) → `modelo`.

---

## 8. Configuración (`.env`)

| Variable | Consumidor | Uso |
|---|---|---|
| `DB_ROOT_PASSWORD`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_PORT` | compose → `db`; `api.config` | Credenciales y BD principal. |
| `DB_NAME_OPENBB`, `DB_NAME_FINNHUB` | compose → `db` (init); `api.config` | Nombres de BDs secundarias. |
| `DB_HOST` | `api` (compose lo fija a `db`) | Host MySQL. |
| `POLYGON_API_KEY`, `POLYGON_REQUESTS_PER_MINUTE` | `api` | Habilita polling de la fuente `yfinance`. |
| `FINNHUB_API_KEY`, `FINNHUB_REQUESTS_PER_MINUTE` | `api` | Habilita polling de la fuente `finnhub`. |
| `OPENBB_PROVIDER`, `OPENBB_API_KEY` | `api` | Provider subyacente de OpenBB. |
| `BEA_API_KEY` | `api` (`fetch_data`) | Descarga del índice de precios PCE (inflación) a `data/raw/bea_pce_monthly.csv`. |
| `POLL_INTERVAL_SECONDS`, `POLYGON_LOOKBACK_DAYS`, `BACKFILL_START`, `DEFAULT_SOURCE` | `api` | Cadencia e historial. |
| `REFRESH_SECONDS` | `app` | Intervalo del `dcc.Interval`. |
| `LOG_LEVEL` | `api`, `app` | Nivel loguru. |
| `API_URL` | `app` (compose: `http://api:8000`) | Base URL del cliente. |
| `MODEL_URL` | `api` (compose: `http://modelo:8001`) | Servicio de modelo para el proxy. |
| `HORIZONTES`, `INICIO_VALIDACION`, `INICIO_HOLDOUT`, `GARCH_ANIOS`, `SEMILLA`, `FORECAST_INTERVAL_SECONDS` | `modelo` | Opcionales; ver `modelo/src/modelo/config.py`. |

---

## 9. Tests y herramientas

- Cada servicio: `uv sync`, `uv run pytest`, `uv run ruff check .` (desde `api/` o `app/`); o `make install|test|lint|lint-fix` desde la raíz.
- `api/tests/test_core.py`: `test_correlation_matrix_returns`, `test_rolling_length`, `test_rate_limiter_spacing`, `test_frame_to_bars`.
- `api/tests/test_sources.py`: `test_registry_default_and_lookup`, `test_repo_routes_to_source_database`, `test_openbb_frame_to_bars`, `test_finnhub_quote_to_bar`.
- `app/tests/test_axes.py`: `test_assign_axes`, `test_axis_layout`, `test_year_window`, `test_timeline_two_units`, `test_apply_relayout`.
- `app/tests/test_indicator_info.py`: `test_all_symbols_have_info`, `test_fallback`.
- `api/tests/test_fetch_data.py`: `test_parse_args_defaults_and_flags`, `test_select_specs`, `test_bea_selection`, `test_pull_inflation_writes_csv`.
- `api/tests/test_bea.py`: periodos BEA, filtrado de series, errores del API, construcción de la URL (sin red).
- `validacion/tests/test_validar_datos.py`: tipos, rangos nominales, duplicados/nulos, congruencia temporal, avisos y comparación entre fuentes.
- `limpieza/tests/test_limpiar_datos.py`: promedio iterativo, bordes/huecos largos, calendario NYSE, flujo completo.
- `modelo/tests/`: deflactación ida y vuelta, features sin fuga, objetivos alineados, purga, folds, forma de cada modelo, GARCH con parámetros fijos vs `arch`, calibración/cobertura, campeones, registro (guardar/cargar/promover), bandas ordenadas, sesiones NYSE, monitoreo en vivo.
- Makefile: `data` (descarga + CSV, sin dashboard), `validate` (pandera sobre `data/raw`), `clean-data` (limpieza + validación de `data/interim`), `eda` (ejecuta notebooks + HTML), `train` (modelo en contenedor), `model` (versión en producción), `run`, `run-logs`, `stop`, `down`, `reset-db` (destructivo), `logs S=…`, `health`, `status`, `mysql`, `shell`, `dev-api`, `dev-app`, `fix-db-grants`.

---

## 10. Cómo extender

| Quiero… | Tocar |
|---|---|
| Agregar una fuente de datos | Nuevo `DataProvider` en `api/src/api/providers/`; nuevo `SourceSpec` en `sources/registry.py::build_specs`; variable `db_name_<x>` en `config.py`; crear la BD y GRANT (`db/init/000_databases.sh` + `.sql` para volúmenes existentes); exponer en `compose.yaml`/`.env.example`. |
| Agregar un indicador | Fila en `indicators` (`001_schema.sql` y `sources/schema.py::SEED`); descripción en `app/.../indicator_info.py`. |
| Soportar una unidad nueva (eje Y) | `app/src/app/axes.py::UNIT_STYLES`. |
| Nuevo endpoint | Función en `api/src/api/routers/*.py` (usar `Depends(get_repo)`); método en `Repository` si toca BD; `fetch_*` en `app/.../api_client.py`; callback en `callbacks.py`. |
| Nueva gráfica | Constructor en `figures.py`; `dcc.Graph` con id en `layout.py`; callback en `callbacks.py`. |
| Marcar una fuente como "en vivo" (auto-pin) | `callbacks.py::LIVE_SOURCES`. |

---

## 11. Notas / inconsistencias detectadas

- `README.md` lista solo 6 endpoints; el código expone además `/quotes`, `/sources` y `/ticks`.
- `app/config.py` usa `REFRESH_SECONDS=5` por defecto, pero `compose.yaml` y `.env.example` fijan `1`.
- `.env.example` incluye un valor en `FINNHUB_API_KEY` que parece una clave real; conviene rotarla y dejar la plantilla vacía.
- `example.py` es un prototipo anterior (dashboard agrícola con `mysql.connector`) que no participa en `compose.yaml`.
- Los ticks del microscopio viven en memoria del proceso `api`; se pierden al reiniciar el contenedor.
