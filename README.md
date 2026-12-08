# InterSect

InterSect es una plataforma para **explorar y pronosticar el precio de 11 acciones del Dow Jones**
(IBM, JPM, JNJ, HD, KO, XOM, CAT, DIS, LIN, PLD y NEE).

Artículo de Medium: https://medium.com/@es.ramonet/intersect-del-dato-crudo-al-pron%C3%B3stico-en-producci%C3%B3n-2d9ed8e675ed

Descarga precios diarios de varios proveedores, los guarda en MySQL, los valida y limpia, y los analiza en dólares
reales (descontando la inflación). Con eso entrena un modelo de series de tiempo y lo sirve en un dashboard web.
Todo corre en contenedores Docker, y cada paso se repite con un solo comando.

El proyecto aplica el ciclo completo de MLOps:
- obtención de datos;
- validación y limpieza;
- análisis exploratorio;
- entrenamiento y evaluación;
- despliegue;
- monitoreo.

> 📄 Artículo en Medium: *(enlace pendiente)*

## Qué puedes hacer

- **Explorar el mercado** (http://localhost:8050):
  - comparar el precio de varias emisoras en el tiempo;
  - ver la matriz de correlación y la correlación móvil entre pares;
  - seguir cotizaciones recientes.
- **Ver los pronósticos** (http://localhost:8050/pronostico, o el botón *Ver pronósticos ↗* del dashboard):
  - precio esperado de cada emisora para las próximas 1 a 5 sesiones, con intervalos de confianza de 80% y 95%;
  - métricas del modelo en producción;
  - qué tan seguido el precio real cae dentro de los intervalos (monitoreo).
- **Consultar la API REST** (http://localhost:8000/docs): series, correlaciones, pronósticos y métricas del modelo.

## Cómo funciona

```
 Proveedores (yfinance, Polygon, Finnhub, OpenBB) · BEA (inflación)
                │
                ▼
 ┌──────────────────┐     ┌──────────────────┐     ┌──────────────────┐
 │ api  (FastAPI)   │◄───►│ db   (MySQL)     │◄───►│ modelo (FastAPI) │
 │ ingesta + REST   │     │ precios y        │     │ inferencia       │
 └────────┬─────────┘     │ pronósticos      │     └────────▲─────────┘
          │               └──────────────────┘              │
          │  HTTP                                           │ lee modelos/PRODUCCION
          ▼                                                 │ (generado con make train)
 ┌──────────────────┐                                       │
 │ app  (Dash)      │      la API reenvía /forecast, /model y /monitoring al servicio modelo
 │ dashboard web    │
 └──────────────────┘
```

| Servicio | Qué hace |
|---|---|
| `db` | MySQL 8.4. Guarda los precios diarios (una base por proveedor) y la bitácora de pronósticos. |
| `api` | Descarga y actualiza periódicamente los precios, y expone los datos y correlaciones por REST. Es el único punto de entrada del dashboard. |
| `modelo` | Carga el modelo en producción, recalcula los pronósticos cada 15 minutos y los guarda para monitorearlos. |
| `app` | Dashboard en Dash/Plotly. |

## Inicio rápido

**Requisitos:** Docker con Compose v2, `make` y [uv](https://docs.astral.sh/uv/) (este último solo para validar,
limpiar y analizar los datos fuera de Docker). Para el modelo también se necesita una clave gratuita de la API del
BEA, que se usa para descargar la inflación: https://apps.bea.gov/api/signup/

```bash
make env          # crea .env a partir de .env.example; edita contraseñas y agrega BEA_API_KEY
make data         # descarga precios e inflación → data/raw/
make clean-data   # valida, limpia e imputa → data/interim/
make train        # entrena, evalúa y publica el modelo → modelos/ (≈4 min)
make run          # levanta todo: dashboard en :8050, API en :8000
```

Si solo quieres el dashboard de exploración, basta con `make env && make run`: la API descarga los precios sola al
arrancar. La página de pronósticos avisará que falta ejecutar `make train`.

## Ciclo de vida del modelo

| Etapa | Qué se hace | Comando | Resultado |
|---|---|---|---|
| 1. Datos | Descarga del historial diario completo de cada emisora (desde 1962 para las más antiguas) y del índice de precios PCE del BEA para medir la inflación. Cada proveedor se guarda por separado. | `make data` | `data/raw/` |
| 2. Validación | Revisión del esquema y de reglas de calidad (tipos, duplicados, rangos de precio, saltos extremos, huecos, coherencia entre proveedores). Los errores detienen el flujo; los avisos solo se reportan. | `make validate` | `data/validacion/reporte.json` |
| 3. Limpieza | Alineación al calendario de la bolsa de Nueva York, eliminación de duplicados e imputación de huecos cortos, marcando cada valor imputado. | `make clean-data` | `data/interim/` |
| 4. Análisis exploratorio | Inflación, rendimientos, estacionariedad, estacionalidad y correlaciones, en dólares reales. Sus conclusiones definen el diseño del modelo. | `make eda` | `EDA/*.ipynb` y `EDA/reportes/` |
| 5. Entrenamiento | Validación walk-forward, selección del mejor modelo, prueba final con datos no vistos y publicación solo si pasa las compuertas de calidad. | `make train` | `modelos/<versión>/` |
| 6. Despliegue | El servicio `modelo` carga la versión publicada y genera pronósticos a partir de los datos más recientes. | `make run` | `/pronostico`, `/forecast` |
| 7. Monitoreo | Cada pronóstico se guarda y se compara con el precio que realmente ocurrió. | (automático) | `/monitoring` |

## El modelo

**Qué pronostica.** El precio de cierre de cada emisora a 1–5 sesiones, con intervalos de 80% y 95%.

**Por qué con intervalos.** El análisis exploratorio mostró dos cosas:
- **La dirección del precio es casi impredecible.** Ningún modelo le gana de forma consistente al *random walk*
  ("el precio de mañana será igual al de hoy").
- **El tamaño de los movimientos (la volatilidad) sí es predecible.**

Un buen pronóstico, entonces, no es un número exacto sino un rango confiable. El modelo tiene dos partes:

| Parte | Candidatos evaluados | Cómo se elige |
|---|---|---|
| **Centro**: rendimiento esperado | *Random walk*, media histórica, AR(1) y *gradient boosting* entrenado con las 11 emisoras | El que más reduce el error frente al *random walk* (Theil's U). Si ninguno lo mejora, se usa el *random walk*. |
| **Ancho**: volatilidad esperada | Volatilidad móvil de 21 días, HAR-RV, GARCH(1,1) con distribución t y *gradient boosting* | El de menor error de volatilidad (QLIKE) |

**Cómo se calcula el pronóstico.**
- Se modela en **dólares reales** (sin inflación) y el precio se convierte de vuelta a dólares nominales con la
  inflación esperada.
- Los intervalos se **calibran** con los errores observados en la validación, de modo que el de 95% realmente
  contenga al precio cerca del 95% de las veces.

**Variables de entrada.**
- rendimientos recientes;
- volatilidad móvil;
- volumen;
- movimiento del mercado (el resto de las emisoras);
- inflación;
- calendario.

**Evaluación.**
- **Validación walk-forward:** se entrena con los datos hasta cierto año y se evalúa en el año siguiente, de 2010 a
  2026, sin que ningún dato futuro se filtre al entrenamiento.
- **Prueba final:** los últimos seis meses (desde junio de 2026) se reservan sin tocar hasta el final.

**Resultados del modelo actual:**

| Métrica | Validación 2010–2026 | Prueba final |
|---|---|---|
| Centro (media histórica): error relativo al *random walk* (Theil's U) | 0.9996 | 1.0000 |
| Volatilidad (*gradient boosting*): mejora en QLIKE frente a la volatilidad móvil | −0.125 | −0.045 |
| Cobertura de los intervalos de 95% / 80% | 95% / 80% | 94% / 77% |

En resumen, el centro equivale en la práctica al *random walk*, como anticipaba el análisis, y el valor del modelo
está en sus intervalos: la volatilidad se pronostica mejor que con el método ingenuo y las bandas cubren lo esperado.

**Publicación de versiones.**
- Cada entrenamiento genera una versión en `modelos/<fecha>-<commit>/` con:
  - los modelos;
  - las métricas;
  - un `reporte.md` legible;
  - los metadatos necesarios para reproducirla: hash de los datos, versiones de librerías, semilla y commit.
- Solo se publica (`modelos/PRODUCCION`) si el intervalo de 95% cubre entre 90% y 100% en la prueba final y si la
  volatilidad no es peor que la del método ingenuo.
- El servicio toma la versión nueva sin reiniciarse.

Ver el reporte del modelo publicado: `cat modelos/$(cat modelos/PRODUCCION)/reporte.md`

## Estructura del repositorio

```
api/          Ingesta de datos y API REST (FastAPI)
app/          Dashboard (Dash)
modelo/       Entrenamiento y servicio de inferencia del modelo
validacion/   Validación de datos (pandera)
limpieza/     Limpieza e imputación
EDA/          Notebooks del análisis exploratorio
db/init/      Esquema inicial de MySQL
docs/         CODEMAP.md: mapa detallado del código
compose.yaml  Orquestación de los cuatro servicios
Makefile      Comandos del proyecto (make help)
```

`data/` y `modelos/` no se versionan: se regeneran con `make data`, `make clean-data` y `make train`.

## Comandos útiles

`make help` lista todos los comandos. Los más usados:

| Tarea | Comando |
|---|---|
| Levantar / detener / eliminar contenedores (conserva datos) | `make run` · `make stop` · `make down` |
| Ver estado y logs | `make ps` · `make logs` (o `make logs S=modelo`) |
| Salud y frescura de los datos | `make health` · `make status` |
| Modelo publicado, campeones y compuertas | `make model` |
| Publicar un modelo aunque no pase las compuertas | `make train TRAIN_ARGS="--force"` |
| Recargar todo el histórico de una fuente | `make data DATA_ARGS="--full --sources yfinance"` |
| Consola MySQL | `make mysql` |
| Tests y lint de todos los proyectos | `make test` · `make lint` |
| Borrar contenedores **y la base de datos** | `make reset-db` |

## Configuración

Todo se configura en `.env` (plantilla en `.env.example`). Variables principales:

| Variable | Para qué |
|---|---|
| `DB_*` | Credenciales y nombres de las bases MySQL. |
| `BEA_API_KEY` | Inflación (índice de precios PCE). Necesaria para el análisis y el modelo. |
| `POLYGON_API_KEY`, `FINNHUB_API_KEY`, `OPENBB_*` | Proveedores opcionales; sin clave se omiten. |
| `POLL_INTERVAL_SECONDS`, `REFRESH_SECONDS` | Cada cuánto se actualizan los precios y el dashboard. |
| `DEFAULT_SOURCE` | Proveedor que se muestra por defecto (`yfinance`). |

Tras cambiar `.env`, ejecuta `make run` para aplicar los cambios.

**Sobre los proveedores.** Cada proveedor tiene su propia base de datos y sus datos no se mezclan; el dashboard
permite elegir cuál ver. El modelo se entrena con **yfinance**, que tiene el historial más largo y completo. En el plan
gratuito, Polygon cubre unos 2 años y Finnhub solo la cotización del día.

## Desarrollo

Cada carpeta (`api/`, `app/`, `modelo/`, `validacion/`, `limpieza/`, `EDA/`) es un proyecto `uv` independiente:

```bash
cd modelo
uv sync                  # dependencias
uv run pytest            # tests
uv run ruff check .      # lint
```

Para correr servicios sin Docker: `make dev-api` (levanta solo MySQL en Docker) y `make dev-app`.
Para abrir los notebooks en VS Code o Jupyter, usa el kernel **InterSect EDA (uv)** que crea `make eda`.

`docs/CODEMAP.md` describe cada archivo, endpoint y flujo de datos en detalle.

## Solución de problemas

**La `api` se reinicia con `Access denied for user 'intersect'@'%' to database '...'`.**
- **Causa:** la base de datos se creó con una versión anterior del proyecto, así que le faltan bases y permisos.
- **Solución, conservando los datos:** `make fix-db-grants` y luego `make run`.
- **Alternativa, empezando de cero (borra los datos):** `make reset-db` y luego `make run`.

**La página de pronósticos dice "No hay modelo en producción".**
- Ejecuta `make train`. Requiere haber corrido antes `make data` con `BEA_API_KEY` y `make clean-data`.
- El servicio toma el modelo nuevo en los siguientes minutos, sin reiniciarse.
