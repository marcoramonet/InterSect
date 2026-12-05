# InterSect

Dashboard (Dash) para explorar correlaciones entre indicadores de mercado en series de tiempo.

## Arquitectura
- `db`: MySQL 8.4 (esquema + 11 tickers en `db/init/`).
- `api`: FastAPI + APScheduler. Una fuente por proveedor (yfinance, Polygon, Finnhub, OpenBB), cada una con su
  backfill (idempotente, upsert) y polling cada `POLL_INTERVAL_SECONDS` usando solo ese proveedor; Polygon respeta
  el límite de 5 req/min del plan gratuito (datos EOD, sin tiempo real verdadero). Endpoints: `/health`, `/status`, `/indicators`, `/series`,
  `/correlation/matrix`, `/correlation/rolling`.
- `modelo`: FastAPI + APScheduler. Servicio de inferencia que carga el modelo en producción (`modelos/PRODUCCION`,
  generado con `make train`), pronostica el precio de las 11 emisoras a 1–5 sesiones con banda 80/95% y guarda cada
  pronóstico en la tabla `forecasts` para monitorearlo. La API lo expone en `/forecast`, `/model` y `/monitoring`.
- `app`: Dash; solo habla con la API. Un eje vertical por unidad (color-coded), ventana de años editable,
  matriz de correlación de Pearson y correlación móvil. El botón **Ver pronósticos ↗** abre en una ventana nueva la
  página http://localhost:8050/pronostico: tabla con las predicciones de las 11 emisoras, cono de precio por emisora,
  tarjeta del modelo y monitoreo de cobertura.

## Comandos
Todos desde la raíz del proyecto (requiere Docker con Compose v2).

| Tarea | Comando |
|---|---|
| Configurar (una vez) | `cp .env.example .env` y editar contraseñas / `POLYGON_API_KEY` |
| Construir imágenes | `docker compose build` (`--no-cache` para forzar) |
| Correr (segundo plano) | `docker compose up -d --build` |
| Correr (con logs en pantalla) | `docker compose up --build` |
| Pausar (congela procesos) | `docker compose pause` |
| Reanudar tras pausa | `docker compose unpause` |
| Detener (conserva contenedores y datos) | `docker compose stop` |
| Iniciar tras detener | `docker compose start` |
| Parar por completo (elimina contenedores, conserva datos) | `docker compose down` |
| Parar y **borrar la base de datos** (destructivo) | `docker compose down -v` |
| Reiniciar un servicio | `docker compose restart app` (o `api`, `db`) |
| Reconstruir un solo servicio | `docker compose up -d --build app` |
| Ver estado | `docker compose ps` |
| Ver logs | `docker compose logs -f` (o `logs -f api`) |
| Salud / frescura de datos | `curl localhost:8000/health` · `curl localhost:8000/status` |
| Consola MySQL | `docker compose exec db sh -c 'mysql -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE"'` |
| Shell en un servicio | `docker compose exec api sh` |
| Validar compose/.env | `docker compose config` |

Dashboard: http://localhost:8050 · API: http://localhost:8000/docs

Variables útiles en `.env`: `REFRESH_SECONDS` (refresco del dashboard), `POLL_INTERVAL_SECONDS` (polling Polygon),
`POLYGON_API_KEY`, `LOG_LEVEL`. Tras cambiarlas: `docker compose up -d`.

## Datos para modelado (`make data`)
Descarga las series diarias a las bases de cada fuente (`intersect`, `intersect_finnhub`, `intersect_openbb`) y
exporta una copia en formato largo (`symbol, ts, value, volume, source`) a `data/raw/<fuente>_daily.csv`.
Es independiente del dashboard: solo levanta `db` y un contenedor efímero de `api` que ejecuta
`python -m api.fetch_data` (no arranca el servidor ni `app`). Es idempotente (upsert por `indicator_id, ts`).

| Uso | Comando |
|---|---|
| Backfill incremental + CSV de todas las fuentes | `make data` |
| Recargar todo el histórico de una fuente | `make data DATA_ARGS="--full --sources yfinance"` |
| Desde una fecha, incluyendo últimas barras del proveedor realtime | `make data DATA_ARGS="--full --start 2020-01-01 --poll"` |
| Solo BD, sin CSV | `make data DATA_ARGS="--no-export"` |

**Inflación (BEA).** Con `BEA_API_KEY` en `.env` (UserID gratuita en https://apps.bea.gov/api/signup/), `make data`
también descarga el índice de precios **PCE** mensual (NIPA tabla 2.8.4, 2017=100): general (`DPCERG`) y subyacente sin
alimentos ni energía (`DPCCRG`), desde un año antes de `BACKFILL_START`, a `data/raw/bea_pce_monthly.csv`
(`ts, series_code, series, line, value, unit`). Sin clave se omite con un aviso; `DATA_ARGS="--sources bea"` descarga solo esta serie.

`data/` está en `.gitignore`: los datos se regeneran con `make data`.

### Validación (`make validate`)
`validacion/validar_datos.py` (pandas + pandera) revisa cada `data/raw/<fuente>_daily.csv` y escribe
`data/validacion/reporte.json`. Termina con código 1 si hay **errores**; los **avisos** solo se reportan.

| Nivel | Chequeos |
|---|---|
| Error (esquema pandera) | Columnas exactas y en orden; tipos (`symbol`/`source` texto, `ts` fecha, `value` float, `volume` entero nullable); sin nulos salvo `volume`; `(symbol, ts)` único; símbolos del catálogo; proveedor permitido por base; fechas entre 2018-01-01 y hoy, solo días hábiles; precio > 0, finito y ≤ 100,000; volumen ≥ 0; \|rendimiento diario\| ≤ 50%; huecos entre sesiones ≤ 7 días; todos los símbolos presentes. |
| Aviso | \|rendimiento diario\| > 15%; huecos > 4 días; volumen nulo o 0; precio sin cambio ≥ 5 sesiones; fechas sin todos los símbolos; sesiones por año fuera de [240, 256]; datos con más de 5 días de antigüedad; diferencias > 1% en el precio de la misma fecha entre fuentes. |

### Limpieza e imputación (`make clean-data`)
`limpieza/limpiar_datos.py` toma `data/raw/<fuente>_daily.csv` y escribe `data/interim/<fuente>_daily.csv`
(más `limpieza_reporte.json`), y después valida el resultado con el mismo esquema de `validacion/`.

1. Normaliza texto y tipos; precios ≤ 0 o no finitos y volúmenes negativos pasan a faltantes.
2. Descarta símbolos fuera del catálogo, duplicados `(symbol, ts)` y filas en días **sin sesión NYSE**
   (fines de semana y feriados, según `pandas_market_calendars`).
3. Reindexa cada símbolo a las sesiones NYSE: solo los **días de trading** ausentes cuentan como faltantes.
4. Imputa precio y volumen con **promedio iterativo**: en un hueco entre `a` (último dato) y `b` (siguiente),
   `x1 = (a + b)/2`, `x2 = (x1 + b)/2`, … Máximo 7 sesiones seguidas; los bordes (sin `a` o sin `b`) no se imputan.
5. Agrega las banderas `imputado` (precio) y `volumen_imputado`.

### Análisis exploratorio (`make eda`)
Notebooks en `EDA/` (proyecto uv aparte; leen `data/interim/yfinance_daily.csv` y `data/raw/bea_pce_monthly.csv`,
así que requieren `make data` con `BEA_API_KEY` y `make clean-data`). `make eda` los ejecuta y exporta HTML a `EDA/reportes/` (ignorado por git; los `.ipynb`
se versionan con sus salidas). Para abrirlos en VS Code/Jupyter usar el kernel **InterSect EDA (uv)**.

Los precios se analizan en **USD reales** (constantes del último mes con PCE publicado): `eda_utils.load_long`
deflacta con el índice PCE de BEA (`data/raw/bea_pce_monthly.csv`, requiere `BEA_API_KEY`), interpolado a diario y
extrapolado después del último dato publicado. Para repetir el análisis en nominales: `DOLLARS = "nominal"` en `EDA/eda_utils.py`.

| Notebook | Contenido |
|---|---|
| `00_inflacion` | PCE e inflación anual, deflactor diario, crecimiento nominal vs. real, efecto en rendimientos. |
| `01_perfil_datos` | Granularidad, tipos, nulos, cardinalidad, cobertura, proveedores, comparación entre fuentes. |
| `02_precios_y_rendimientos` | Precios, crecimiento indexado, drawdowns, rendimientos log (colas, Q-Q), eventos extremos, volatilidad móvil, volumen. |
| `03_estacionariedad_autocorrelacion` | ADF/KPSS, ACF/PACF, Ljung–Box, ARCH-LM. |
| `04_estacionalidad` | Día de la semana, mes, cambio de mes (Kruskal–Wallis, Mann–Whitney), STL. |
| `05_correlaciones` | Correlación de rendimientos, PCA, correlación móvil, adelanto/rezago, Granger. |
| `06_conclusiones` | Hallazgos y decisiones para el modelado. |

### Modelado (`make train`)
Pronóstico del **precio a 1–5 sesiones con banda de incertidumbre** (`modelo/`, proyecto uv que se ejecuta en contenedor).
Requiere `make data` (con `BEA_API_KEY`) y `make clean-data`.

Por qué una banda: el EDA mostró que el rendimiento casi no tiene memoria (ningún modelo le gana de forma consistente al
*random walk*), pero la volatilidad sí es predecible. Por eso el modelo tiene dos partes, ambas en rendimiento log real:

| Parte | Candidatos | Elección |
|---|---|---|
| Centro μ_h (rendimiento esperado) | Random walk, media histórica, AR(1) directo, boosting global (`HistGradientBoostingRegressor`, 11 emisoras) | Menor Theil's U vs random walk; si ninguno baja de 1, se usa el random walk |
| Ancho σ_h (volatilidad) | Vol. móvil 21 d (ingenua), HAR-RV, GARCH(1,1)-t por emisora, boosting sobre log de varianza realizada | Menor QLIKE |

Los intervalos son μ + σ·q, con cuantiles q calibrados empíricamente; el precio nominal se reconstruye con la inflación
PCE esperada. Variables: rezagos de rendimiento, volatilidades móviles, volumen, factor de mercado, inflación a/a y calendario.

| Paso | Detalle |
|---|---|
| Validación | Walk-forward con ventana expansiva y reentrenamiento anual (un fold por año desde 2010), purgado para que ningún objetivo cruce el corte. |
| Holdout | Últimos meses (desde `INICIO_HOLDOUT`, 2026-06-01), sin usar hasta el final. |
| Métricas | MAE, RMSE, Theil's U, precisión direccional (centro); QLIKE (volatilidad); cobertura y ancho de los intervalos. |
| Compuertas | Cobertura del 95% en holdout dentro de ±5 pp y volatilidad del campeón no peor que la ingenua. Si fallan, se guarda sin promover. |
| Artefacto | `modelos/<AAAAMMDD-HHMMSS>-<git sha>/`: modelos, calibración, métricas, `metadata.json` (hash de datos, versiones de librerías, semilla), `holdout.csv` y `reporte.md`. `modelos/PRODUCCION` apunta a la versión servida. |
| Servicio | Cada 15 min recarga `PRODUCCION` si cambió, lee las últimas sesiones de MySQL, pronostica y guarda en `forecasts`. |
| Monitoreo | `/monitoring`: cobertura móvil de los intervalos y error vs random walk, en el holdout y en vivo (pronósticos guardados contra el precio realizado). |

| Uso | Comando |
|---|---|
| Entrenar, evaluar y promover (≈4 min) | `make train` |
| Promover aunque fallen las compuertas | `make train TRAIN_ARGS="--force"` |
| Ver el reporte del último modelo | `cat modelos/$(cat modelos/PRODUCCION)/reporte.md` |
| Servir (el servicio toma el modelo nuevo sin reiniciar) | `make run` |
| Versión en producción, campeones y compuertas | `make model` |
| Pronóstico y monitoreo por API | `curl "localhost:8000/forecast?symbol=IBM"` · `curl "localhost:8000/monitoring?symbol=IBM&h=1"` |
| Entrenar sin Docker | `cd modelo && uv run python -m modelo.entrenar` |

Flujo completo desde cero: `make env` → `make data` → `make clean-data` → `make train` → `make run`.

## Desarrollo
Cada servicio (`api/`, `app/`, `modelo/`), `validacion/`, `limpieza/` y `EDA/` usan `uv`; dentro de su carpeta:

| Tarea | Comando |
|---|---|
| Instalar dependencias | `uv sync` |
| Tests | `uv run pytest` |
| Lint (y autofix) | `uv run ruff check .` (`--fix`) |
| Dashboard sin Docker | `cd app && API_URL=http://localhost:8000 uv run python -m app.main` |
| API sin Docker | `cd api && uv run uvicorn api.main:app --reload --port 8000` (requiere MySQL accesible, p. ej. `docker compose up -d db`) |

## Fuentes de datos
La API mantiene un registro de fuentes (`api/src/api/sources/registry.py`); cada una tiene su propia base MySQL
(`intersect` para yfinance, `intersect_polygon`, `intersect_finnhub`, `intersect_openbb`) y su propio backfill/polling.
**Las fuentes no se mezclan**: cada base y cada `data/raw/<fuente>_daily.csv` contiene solo datos de su proveedor,
aunque eso deje años sin cubrir (Polygon gratuito: ~2 años; Finnhub gratuito: solo cotización actual, sin velas
históricas). `make data` borra de cada base las filas de otros proveedores. Volúmenes MySQL creados antes de
`intersect_polygon`: correr `make fix-db-grants` una vez. Todos los endpoints
aceptan `?source=<nombre>` (por defecto `DEFAULT_SOURCE`); `GET /sources` lista las disponibles. El dashboard
permite elegir una sola fuente y consulta la base correspondiente.

OpenBB: `OPENBB_PROVIDER` (default `yfinance`, sin clave) y `OPENBB_API_KEY` para otros providers (p. ej. `fmp`).
Con `yfinance` los datos de fondo coinciden con la otra fuente; para independencia real usa otro provider.

Finnhub (`finnhub-python`): fuente `finnhub` con base `intersect_finnhub`; backfill con yfinance y polling de `quote()` cada
`POLL_INTERVAL_SECONDS` (actualiza la barra del día). Requiere `FINNHUB_API_KEY` (plan gratis: 60 req/min,
`FINNHUB_REQUESTS_PER_MINUTE`); sin clave no hay polling.

Agregar una fuente: crear un `DataProvider` en `api/providers/`, añadir un `SourceSpec` en `build_specs` y una base
de datos (`ensure_schema` crea tablas y catálogo al arrancar, pero la base debe existir y tener permisos para el usuario).

### Solución de problemas: `Access denied for user 'intersect'@'%' to database 'intersect_finnhub'`
Síntoma: la `api` se reinicia en bucle con `(1044, "Access denied for user 'intersect'@'%' to database 'intersect_finnhub'")`
y `docker compose up` termina con `dependency failed to start: container intersect-api-1 is unhealthy`.

Causa: el volumen MySQL (`db_data`) se creó antes de las multi-fuente. Los scripts de `db/init/` solo corren en volúmenes
nuevos, así que las bases `intersect_openbb` / `intersect_finnhub` y sus permisos nunca se crearon.

Solución conservando los datos (ejecutar como comandos **separados**, uno por línea):
```
docker compose up -d db
docker compose exec -T db sh -c 'mysql -uroot -p"$MYSQL_ROOT_PASSWORD"' < db/init/000_databases_existing_volume.sql
docker compose up --build
```
Si cambiaste `DB_USER` o `DB_NAME_*` en `.env`, ajusta los nombres en el `.sql` antes de ejecutarlo. Para verificar:
`docker compose exec db sh -c 'mysql -uroot -p"$MYSQL_ROOT_PASSWORD" -e "SHOW GRANTS FOR \"intersect\"@\"%\""'`.

Alternativa (**borra todos los datos**): `docker compose down -v && docker compose up --build`.

Agregar un indicador: insertar fila en `indicators` (symbol, name, unit, kind). Nuevas unidades: `app/src/app/axes.py`.
