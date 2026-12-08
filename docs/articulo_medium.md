# InterSect: del dato crudo al pronóstico en producción

## Un caso práctico de MLOps para pronosticar con intervalos de confianza el precio de 11 acciones del Dow Jones

Casi todos los tutoriales de pronóstico bursátil terminan igual: un notebook, una gráfica en la que la predicción parece seguir muy bien al precio real y una métrica que no se compara con nada. El problema es que esa gráfica suele engañar. Un modelo que solo copia el precio de ayer también "sigue" muy bien al precio real.

**InterSect** nació como un prototipo de visualización con Docker, una API y una base de datos. Con el tiempo creció hasta convertirse en un sistema completo de ciencia de datos. El sistema descarga precios de varios proveedores, los valida y los limpia, los analiza en dólares reales, entrena y evalúa un modelo de series de tiempo, lo publica solo si pasa unas compuertas de calidad y vigila en producción qué tan bien pronostica.

En este artículo explico qué hace el sistema, cómo está construido y cómo apliqué cada etapa del ciclo de vida de MLOps, con evidencia de cada una. Todo el código está en GitHub y el sistema completo se levanta con cinco comandos.

> 🔗 Repositorio: https://github.com/marcoramonet/InterSect

---

## El problema

El objetivo es **pronosticar el precio de cierre de 11 acciones del Dow Jones para las próximas 1 a 5 sesiones**: IBM, JPM, JNJ, HD, KO, XOM, CAT, DIS, LIN, PLD y NEE. Elegí emisoras de sectores distintos (tecnología, banca, salud, consumo, energía, industria, entretenimiento, químicos, bienes raíces y servicios públicos) y con historias largas. Seis de ellas cotizan desde 1962.

Desde el principio tomé dos decisiones que definieron el resto del proyecto:

1. **Analizar en dólares reales.** Un precio de 1970 y uno de 2026 no se pueden comparar sin descontar la inflación. Para hacerlo, InterSect descarga el índice de precios PCE del Bureau of Economic Analysis (BEA) y deflacta todas las series.
2. **Pronosticar un rango y no solo un número.** Como veremos en el análisis exploratorio, la dirección del precio es prácticamente impredecible a corto plazo, pero la magnitud de sus movimientos (la volatilidad) sí se puede predecir. Un pronóstico útil es entonces un intervalo confiable: "con 95% de probabilidad, KO cerrará entre X y Y dentro de tres sesiones".

---

## Qué hace InterSect

El usuario interactúa con tres interfaces:

**1. Dashboard de exploración** (`localhost:8050`)

- Compara la evolución de varias emisoras en el tiempo, en precio o en porcentaje de cambio.
- Muestra la matriz de correlación de Pearson (de rendimientos o de precios) en la ventana de años que se elija.
- Calcula la correlación móvil entre cualquier par de emisoras.
- Muestra una franja de cotizaciones recientes que se actualiza sola.
- Permite elegir el proveedor de datos (Yahoo Finance, Polygon, Finnhub u OpenBB).

> 📷 *[Insertar captura del dashboard principal]*

**2. Página de pronósticos** (`localhost:8050/pronostico`)

- Muestra un "cono" de pronóstico por emisora, con el precio esperado y las bandas de 80% y 95% para las próximas cinco sesiones.
- Incluye una tarjeta con la versión del modelo en producción y sus métricas.
- Tiene un panel de monitoreo que indica qué tan seguido el precio real ha caído dentro de las bandas.

> 📷 *[Insertar captura de la página /pronostico]*

**3. API REST** (`localhost:8000/docs`)

- Expone series, cotizaciones, correlaciones, pronósticos, metadatos del modelo y métricas de monitoreo. Su documentación interactiva la genera FastAPI automáticamente.

---

## Arquitectura

InterSect está formado por cuatro servicios que orquesta Docker Compose:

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
 │ app  (Dash)      │   la api reenvía /forecast, /model y /monitoring al servicio modelo
 │ dashboard web    │
 └──────────────────┘
```

- **`db` (MySQL 8.4).** Guarda los precios diarios y la bitácora de pronósticos. Hay una base de datos por proveedor, todas con el mismo esquema: una tabla `indicators` (catálogo de emisoras) y una tabla `observations` (una fila por emisora y día).
- **`api` (FastAPI + APScheduler + SQLAlchemy).** Hace dos trabajos. Al arrancar descarga el historial que falta (*backfill*) y después consulta periódicamente a los proveedores para actualizar las cotizaciones. Además, expone los datos por REST.
- **`modelo` (FastAPI + scikit-learn + arch).** Es el servicio de inferencia. Carga el modelo publicado, recalcula los pronósticos cada 15 minutos y los guarda en MySQL para monitorearlos. No tiene puerto público.
- **`app` (Dash + Plotly).** Es el dashboard, servido con gunicorn.

### Decisiones de diseño

**El dashboard solo habla con la API.** `app` nunca toca MySQL ni el servicio `modelo`. La API es el único punto de entrada y reenvía (*proxy*) las rutas `/forecast`, `/model` y `/monitoring` al servicio de inferencia. Si el modelo no responde, devuelve un error 503 con un mensaje claro ("ejecuta `make train`") en lugar de romper el dashboard. Gracias a esto, la exploración funciona aunque todavía no exista un modelo entrenado.

**Un proveedor por base de datos y sin mezclas.** Cada proveedor escribe en su propia base y los datos nunca se combinan. Así la trazabilidad es total: sé exactamente de dónde viene cada precio. Además, puedo comparar proveedores durante la validación, y el usuario elige en el dashboard cuál quiere ver.

**Proveedores intercambiables.** Todos los proveedores implementan un mismo contrato:

```python
class DataProvider(ABC):
    def fetch_daily(self, symbols, start, end) -> list[Bar]: ...
```

Un registro de fuentes (`SourceRegistry`) asocia a cada fuente su base de datos, su proveedor histórico y su proveedor de actualización. Agregar un proveedor nuevo consiste en escribir una clase y registrar una entrada. Los proveedores con límite de peticiones (Polygon con 5 por minuto y Finnhub con 60) usan un `RateLimiter` que es seguro entre hilos. Los proveedores opcionales que no tienen clave de API simplemente no se registran.

**Arranque ordenado.** Cada servicio tiene un *healthcheck*. La API espera a que MySQL esté sano (`depends_on: condition: service_healthy`) y el dashboard espera a la API. Los esquemas se crean de forma idempotente cada vez que la API arranca.

**Cada etapa es un proyecto independiente.** `api/`, `app/`, `modelo/`, `validacion/`, `limpieza/` y `EDA/` son proyectos de Python separados, gestionados con [uv](https://docs.astral.sh/uv/). Cada uno tiene su propio `pyproject.toml`, su archivo `uv.lock` con versiones fijas, sus pruebas con pytest y su revisión de estilo con ruff. Esto evita conflictos de dependencias entre etapas y fija exactamente qué versión de cada librería se usa.

---

## El ciclo de MLOps, etapa por etapa

Todo el ciclo se ejecuta desde un `Makefile`. Cada etapa es un comando, deja artefactos en disco y se puede repetir.

```bash
make data         # 1. Obtención     → data/raw/
make validate     # 2. Validación    → data/validacion/reporte.json
make clean-data   # 3. Limpieza      → data/interim/
make eda          # 4. EDA           → EDA/reportes/*.html
make train        # 5. Entrenamiento → modelos/<versión>/
make run          # 6. Despliegue    → dashboard, API y servicio de inferencia
                  # 7. Monitoreo     → automático, en /monitoring
```

### 1. Obtención de datos

**Cómo se aplicó.** `make data` levanta MySQL, descarga el historial diario completo de cada emisora con cada proveedor configurado, lo guarda en su base de datos y lo exporta a CSV en `data/raw/`. Ese mismo comando descarga del API del BEA el índice de precios PCE mensual, que es la medida de inflación. Las escrituras en la base son *upserts* (`INSERT … ON DUPLICATE KEY UPDATE`), así que ejecutar el comando dos veces no duplica datos. La API, además, completa automáticamente el historial faltante cada vez que arranca.

**Evidencia.** El CSV de Yahoo Finance contiene **150,714 filas**, desde el 2 de enero de 1962 hasta el 30 de noviembre de 2026. Las credenciales viven en un archivo `.env` que no se versiona. El repositorio solo incluye una plantilla, `.env.example`.

### 2. Validación

**Cómo se aplicó.** `make validate` revisa los CSV con [pandera](https://pandera.readthedocs.io/) en dos niveles de severidad:

- **Errores (detienen el flujo).** Tipos y nulos, emisoras fuera del catálogo, precios no positivos o mayores a 100,000 USD, duplicados de la llave (emisora, fecha), rendimientos diarios mayores a 50% (casi siempre un *split* sin ajustar) y huecos de más de siete días entre sesiones.
- **Avisos (solo se reportan).** Rendimientos diarios mayores a 15%, huecos mayores a cuatro días, volumen cero, datos con más de cinco días de antigüedad y diferencias mayores a 1% entre proveedores en la misma fecha.

Si hay algún error, el script termina con código 1. Funciona como compuerta antes de entrenar.

**Evidencia.** El reporte `data/validacion/reporte.json` de la última corrida tiene **0 errores**. Registra 80 avisos de rendimientos extremos, todos reales (el lunes negro del 19 de octubre de 1987, la crisis de 2008, marzo de 2020), y 39 avisos de huecos, todos por cierres extraordinarios de la bolsa (1968, el 11 de septiembre de 2001, el huracán Sandy en 2012). La comparación entre fuentes muestra que yfinance, Polygon y OpenBB coinciden con una diferencia relativa máxima de **0.001%**.

### 3. Limpieza e imputación

**Cómo se aplicó.** `make clean-data` transforma `data/raw/` en `data/interim/`:

- Normaliza textos y tipos y descarta emisoras fuera del catálogo.
- Elimina los días sin sesión en la Bolsa de Nueva York (fines de semana y feriados) usando el calendario oficial del NYSE de `pandas_market_calendars`.
- Marca como faltantes los valores imposibles, como precios menores o iguales a cero o volúmenes negativos.
- Elimina duplicados y se queda con la última observación.
- Reindexa cada emisora al calendario del NYSE, de modo que los días de operación que faltan aparecen explícitamente como huecos.
- Imputa los huecos de hasta siete sesiones con un promedio iterativo hacia el siguiente dato observado. Los huecos más largos o en los extremos de la serie no se imputan.
- **Marca cada valor imputado** con las columnas `imputado` y `volumen_imputado`, para que ningún análisis posterior confunda un dato inventado con uno observado.

Al terminar, el resultado se vuelve a validar con las mismas reglas.

**Evidencia.** La salida de Yahoo Finance quedó completa y consistente: sin nulos, sin necesidad de imputar y alineada exactamente al calendario del NYSE. Las pruebas de `limpieza/tests/` cubren la fórmula de imputación, los bordes, los feriados y el flujo completo.

### 4. Análisis exploratorio

El EDA está repartido en siete notebooks, del 00 (inflación) al 06 (conclusiones). Todos trabajan en **dólares reales de octubre de 2026**. `make eda` los ejecuta de principio a fin y los exporta a HTML, así que cada cifra se recalcula cuando cambian los datos.

Los hallazgos que más influyeron en el modelo fueron estos:

- **La inflación importa a largo plazo, pero no día a día.** La inflación acumulada de 1962 a 2026 es de 741% (3.3% anual) y explica entre 11% (HD) y 60% (IBM) del crecimiento nominal de cada emisora. Al deflactar, la correlación media entre precios baja de 0.85 a 0.75, porque parte de esa correlación venía de la inflación compartida. En cambio, a escala diaria la diferencia es de menos de un punto base.
- **Los precios no son estacionarios y los rendimientos sí.** Las pruebas ADF y KPSS coinciden en 10 de 11 emisoras. Por eso el modelo pronostica rendimientos y no precios.
- **Las colas son pesadas.** El exceso de curtosis va de 5.9 a 33.1, y la prueba de Jarque–Bera rechaza la normalidad en las 11 emisoras. Esto justifica no suponer intervalos gaussianos.
- **La memoria en la media es débil.** La autocorrelación de primer orden es como máximo 0.13 en valor absoluto. Es estadísticamente significativa por el tamaño de la muestra, pero no sirve en la práctica para predecir.
- **La volatilidad se agrupa con fuerza.** La prueba ARCH-LM es significativa en las 11 emisoras y la autocorrelación de los rendimientos al cuadrado llega a 0.40. **Aquí sí hay algo que predecir.**
- **Existe un factor de mercado común.** El primer componente principal explica 41% de la varianza, pero la causalidad de Granger entre pares sobrevive la corrección de Bonferroni en apenas 1 de 110 pares.

La conclusión fue que el modelo debía tener **dos partes**: un centro (el rendimiento esperado), con el *random walk* como línea base obligatoria, y un ancho (la volatilidad esperada), que es donde realmente se puede aportar valor.

### 5. Entrenamiento y evaluación

**Variable objetivo.** El objetivo es el rendimiento logarítmico real acumulado a h = 1, …, 5 sesiones. El precio pronosticado se reconstruye así:

```
precio(h, q) = P_t · exp( μ_h + σ_h · q + h · π )
```

donde μ es el centro, σ la volatilidad, q un cuantil calibrado y π la inflación esperada por sesión. El término de π convierte el resultado de vuelta a dólares nominales.

**Variables de entrada.** Son 22 variables, todas calculadas con información disponible hasta el día t: los rendimientos de los últimos cinco días, medias y volatilidades móviles (de 5, 21 y 63 días), el cambio en el logaritmo del volumen, el rendimiento y la volatilidad del resto del mercado, la inflación anual, el día de la semana, el mes y la emisora como variable categórica. Las pruebas automatizadas verifican que ninguna variable use información futura.

**Candidatos.**

- Para el centro: *random walk* (rendimiento esperado igual a cero), media histórica, AR(1) y un *gradient boosting* global entrenado con las 11 emisoras.
- Para la volatilidad: volatilidad móvil de 21 días (la línea base ingenua), HAR-RV, GARCH(1,1) con distribución t de Student y un *gradient boosting* de volatilidad.

**Validación walk-forward.** No se mezclan datos al azar. Hay un *fold* por año, de 2010 a 2026, con ventana expansiva: se entrena con todo lo anterior al año y se evalúa en ese año. Los conjuntos se **purgan**: se eliminan las últimas H observaciones antes de cada corte, porque sus objetivos usarían precios posteriores al corte. Sin esta purga, el error se subestima en silencio.

**Selección de campeones.**

- Centro: el modelo con menor **Theil's U** (su error dividido entre el error del *random walk*). Si ningún modelo baja de 1, se usa el *random walk*.
- Volatilidad: el modelo con menor **QLIKE**, una función de pérdida robusta para comparar pronósticos de varianza, medido contra la volatilidad móvil de 21 días.

**Calibración de intervalos.** En lugar de suponer normalidad, que el EDA descartó, calculo los cuantiles empíricos del error estandarizado `z = (y − μ) / σ` en todas las predicciones del walk-forward, por separado para cada horizonte. Los intervalos son μ + σ·q con esos cuantiles.

**Prueba final (*holdout*).** Los últimos seis meses, desde el 1 de junio de 2026, no se tocan hasta el final. Se usan una sola vez, para medir el desempeño del modelo elegido.

### 6. Registro, compuertas y despliegue

**Versionado.** Cada `make train` crea una carpeta `modelos/<fecha>-<commit>/` con:

- `modelos.joblib`: los modelos ajustados con todo el panel.
- `calibracion.json`: los cuantiles por horizonte.
- `metricas.json` y `holdout.csv`: todas las métricas y las predicciones de la prueba final.
- `metadata.json`: el hash SHA-256 de los datos, las versiones de las librerías, la semilla, el commit de git, la lista de variables y el mes base del deflactor.
- `reporte.md`: un reporte legible para personas.

Con estos metadatos, cualquier versión se puede rastrear hasta los datos y el código exactos que la produjeron.

**Compuertas de calidad.** Una versión solo se publica, escribiendo su nombre en el archivo `modelos/PRODUCCION`, si cumple dos condiciones en la prueba final:

1. La cobertura del intervalo de 95% está entre 90% y 100%.
2. El modelo de volatilidad no es peor que la volatilidad móvil ingenua (ΔQLIKE ≤ 0).

Si falla, la versión se guarda pero no se publica. Para publicarla de todos modos hay que pedirlo explícitamente con `make train TRAIN_ARGS="--force"`.

**Despliegue.** El servicio `modelo` revisa el archivo `PRODUCCION` en cada ciclo. Si encuentra una versión nueva, la carga **sin reiniciarse**. Luego lee aproximadamente seis años de precios desde MySQL, construye las variables **con el mismo código que se usó en el entrenamiento** (lo que evita discrepancias entre entrenamiento e inferencia), pronostica y guarda el resultado. El entrenamiento también corre dentro del contenedor del modelo, así que el entorno es idéntico.

### 7. Monitoreo

Cada pronóstico se guarda en la tabla `forecasts` con la llave `(symbol, ts_origen, h, version)`. Cuando llega la fecha objetivo, se compara con el precio que realmente ocurrió. El endpoint `/monitoring` ofrece dos vistas:

- **Offline:** la cobertura y el error en la prueba final, guardados en el artefacto del modelo.
- **En vivo:** la cobertura móvil de las bandas de 80% y 95% en las últimas 20 sesiones y el error absoluto medio frente al *random walk*, calculados con los pronósticos reales del sistema.

Si la cobertura en vivo cae claramente por debajo de lo nominal, es señal de que el régimen de volatilidad cambió y hay que reentrenar. La API también expone `/health` y `/status` (con la frescura de los datos por proveedor), y todos los servicios registran sus eventos con loguru.

> 📷 *[Insertar captura del panel de monitoreo]*

---

## Resultados

La versión en producción, `20261205-203355-ebb91ad`, se entrenó con 147,942 observaciones (1963–2026). Los campeones fueron la **media histórica** para el centro y el **gradient boosting** para la volatilidad.

**Centro: el random walk sigue siendo invencible.**

- Theil's U en la validación walk-forward 2010–2026: **0.9996**.
- Theil's U en la prueba final: **1.0000**.

En la práctica, el centro equivale al *random walk*, exactamente como anticipaba el EDA. La precisión direccional ronda 53%, que es lo que se obtiene diciendo "siempre sube" en un mercado con deriva positiva.

**Volatilidad: aquí sí hay valor.**

- Mejora en QLIKE frente a la volatilidad móvil de 21 días: **−0.125** en validación y **−0.045** en la prueba final (negativo significa mejor).
- En la prueba final, el modelo supera a la línea base en 8 de las 11 emisoras. Las excepciones son CAT, LIN y NEE.

**Intervalos: cubren lo que prometen.**

- En validación, la cobertura es de 95% y 80%, como se esperaría por construcción.
- En la prueba final, la cobertura es de **94.0%** para el intervalo de 95% (entre 92.7% y 95.0% según el horizonte) y de **≈77%** para el de 80%.

La pequeña subcobertura en la prueba final es coherente con el periodo evaluado: incluye una caída de 25% de IBM en un solo día (julio de 2026) y una caída gradual de 53% de CAT desde su máximo.

**Una nota sobre disciplina.** En la prueba final, el GARCH tuvo un QLIKE ligeramente mejor que el *boosting* (−0.054 contra −0.045), y el *boosting* de centro tuvo un Theil's U de 0.995. Habría sido tentador elegir los "ganadores" de la prueba final, pero eso convierte la prueba final en un segundo conjunto de validación y vuelve optimistas las métricas reportadas. Los campeones se eligen solo con el walk-forward, y la prueba final solo se reporta.

---

## Cómo reproducirlo

Se necesita Docker con Compose v2, `make` y uv. También hace falta una clave gratuita del API del BEA para descargar la inflación.

```bash
git clone https://github.com/marcoramonet/InterSect.git
cd InterSect
make env          # crea .env; agrega BEA_API_KEY y define contraseñas
make data         # descarga precios e inflación
make clean-data   # valida, limpia e imputa
make train        # entrena, evalúa y publica (≈4 minutos)
make run          # dashboard en :8050, API en :8000
```

Si solo interesa explorar los datos, basta con `make env && make run`. La API descarga los precios sola al arrancar y la página de pronósticos indica que falta ejecutar `make train`.

Otros comandos útiles:

- `make test` y `make lint`: pruebas y revisión de estilo de los cinco proyectos.
- `make model`: versión en producción, campeones y resultado de las compuertas.
- `make status`: frescura de los datos por proveedor.
- `cat modelos/$(cat modelos/PRODUCCION)/reporte.md`: reporte completo del modelo publicado.

---

## Limitaciones y trabajo futuro

- **El PCE se publica con un mes de rezago.** Las últimas sesiones usan inflación extrapolada; cada pronóstico lo indica con la bandera `pce_extrapolado`. Para horizontes largos, el walk-forward debería usar solo el PCE publicado en cada fecha (*vintage data*).
- **No hay reentrenamiento automático.** El monitoreo detecta la degradación, pero el reentrenamiento todavía se lanza a mano. El siguiente paso natural es programar `make train` y dejar que las compuertas decidan si se publica la nueva versión.
- **Universo pequeño.** Once emisoras de gran capitalización son un buen laboratorio, pero no representan al mercado. Las acciones de baja capitalización o las criptomonedas tendrían otras dinámicas de volatilidad.
- **Los proveedores gratuitos tienen límites.** En el plan gratuito, Polygon cubre unos dos años y Finnhub solo la cotización del día. El modelo se entrena únicamente con Yahoo Finance.

---

## Conclusiones

La lección técnica más importante del proyecto fue aceptar lo que dicen los datos. El EDA anticipó que nadie le gana al *random walk* en la dirección del precio, y la evaluación walk-forward lo confirmó. En lugar de esconder ese resultado detrás de una gráfica bonita, InterSect se diseñó en torno a él: el valor está en **cuantificar la incertidumbre**, y eso sí se puede hacer bien y medir.

La lección de ingeniería fue que MLOps no es una herramienta, sino un conjunto de hábitos:

- Cada etapa es un comando que se puede repetir.
- Cada dato tiene un origen rastreable.
- Cada modelo tiene una versión, un hash de sus datos y un reporte.
- Ninguna versión llega a producción sin pasar compuertas medibles.
- Cada pronóstico se guarda para poder compararlo con la realidad.

Con esos hábitos, un notebook de experimentos se convierte en un sistema que otra persona puede clonar, ejecutar y auditar.

---

*Proyecto final de la materia Ciencia de Datos y sus Metodologías. Código, documentación y mapa detallado de la arquitectura en https://github.com/marcoramonet/InterSect (ver `docs/CODEMAP.md`).*
