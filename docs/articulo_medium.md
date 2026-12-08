# InterSect: del dato crudo al pronóstico en producción

## Un caso práctico de MLOps para pronosticar con intervalos de confianza el precio de 11 acciones del Dow Jones

Muchos tutoriales de pronóstico bursátil terminan con una gráfica en la que la predicción parece seguir al precio real. Esa gráfica suele engañar: un modelo que solo copia el precio de ayer también "sigue" muy bien al precio real.

**InterSect** es un sistema que descarga precios de varios proveedores, los valida y los limpia, los analiza en dólares reales, entrena un modelo de series de tiempo y lo sirve en un dashboard web. El modelo solo llega a producción si pasa unas compuertas de calidad, y después se monitorea su desempeño. En este artículo explico qué hace el sistema, cómo está construido y cómo apliqué cada etapa de MLOps.

> 🔗 Repositorio: https://github.com/marcoramonet/InterSect

---

## El problema

El objetivo es pronosticar el precio de cierre de 11 acciones del Dow Jones (IBM, JPM, JNJ, HD, KO, XOM, CAT, DIS, LIN, PLD y NEE) para las próximas 1 a 5 sesiones. El proyecto se apoya en dos decisiones:

1. **Analizar en dólares reales.** Todas las series se deflactan con el índice de precios PCE del Bureau of Economic Analysis (BEA), para que los precios de distintas décadas sean comparables.
2. **Pronosticar un rango y no un número.** La dirección del precio es casi impredecible a corto plazo, pero la volatilidad sí se puede predecir. Por eso el pronóstico es un intervalo con 80% y 95% de confianza.

---

## Qué hace

- **Dashboard de exploración** (`localhost:8050`): evolución de precios, matriz de correlación, correlación móvil entre pares y cotizaciones recientes, con el proveedor de datos que se elija.
- **Página de pronósticos** (`/pronostico`): el precio esperado de cada emisora con sus bandas de confianza, las métricas del modelo en producción y su monitoreo.
- **API REST** (`localhost:8000/docs`): series, correlaciones, pronósticos y métricas.

> 📷 *[Insertar captura del dashboard y de la página de pronósticos]*

---

## Arquitectura

![Arquitectura de InterSect](img/arquitectura.png)

Cuatro servicios orquestados con Docker Compose:

- **`db` (MySQL 8.4):** guarda los precios, con una base de datos por proveedor, y la bitácora de pronósticos.
- **`api` (FastAPI):** descarga y actualiza los precios periódicamente y los expone por REST.
- **`modelo` (FastAPI + scikit-learn + arch):** carga el modelo publicado y recalcula los pronósticos cada 15 minutos.
- **`app` (Dash + Plotly):** el dashboard.

Hay dos decisiones de diseño clave. La primera es que **el dashboard solo habla con la API**, que reenvía las consultas de pronósticos al servicio `modelo`. Así, la exploración funciona aunque todavía no haya un modelo entrenado. La segunda es que **todos los proveedores implementan el mismo contrato** (`fetch_daily() → list[Bar]`), de modo que agregar uno nuevo consiste en escribir una clase y registrarla.

---

## El ciclo de MLOps

Cada etapa es un comando del `Makefile` que deja artefactos en disco y se puede repetir:

```bash
make data         # 1. Obtención
make validate     # 2. Validación
make clean-data   # 3. Limpieza
make eda          # 4. Análisis exploratorio
make train        # 5. Entrenamiento, evaluación y registro
make run          # 6. Despliegue (7. el monitoreo es automático)
```

### 1. Obtención de datos

Se descarga el historial diario completo de cada emisora y el índice PCE del BEA. Los datos se guardan en MySQL con *upserts* (repetir la descarga no duplica filas) y se exportan a CSV. **Evidencia:** 150,714 filas de Yahoo Finance, de 1962 a noviembre de 2026.

### 2. Validación

Un esquema de [pandera](https://pandera.readthedocs.io/) distingue **errores**, que detienen el flujo (tipos, duplicados, precios imposibles, saltos mayores a 50%), de **avisos**, que solo se reportan (movimientos mayores a 15%, huecos en el calendario, diferencias entre proveedores). **Evidencia:** 0 errores; los 80 avisos de movimientos extremos son eventos reales, como 1987, 2008 o marzo de 2020; y los proveedores coinciden con una diferencia máxima de 0.001%.

### 3. Limpieza

Las series se alinean al calendario oficial del NYSE, se eliminan duplicados y se imputan los huecos de hasta siete sesiones. Cada valor imputado queda marcado en una columna aparte, y el resultado se vuelve a validar.

### 4. Análisis exploratorio

Son siete notebooks que trabajan en dólares reales y se ejecutan completos con `make eda`. Sus hallazgos definieron el modelo:

- La inflación explica entre 11% y 60% del crecimiento nominal de largo plazo, pero a escala diaria su efecto es despreciable.
- Los precios no son estacionarios y los rendimientos sí: se modelan rendimientos.
- Las colas son pesadas (exceso de curtosis de 5.9 a 33.1), así que no conviene suponer normalidad.
- La memoria en la media es débil, pero la volatilidad se agrupa con fuerza (ARCH-LM significativo en las 11 emisoras).

**Conclusión:** el centro del pronóstico difícilmente le ganará al *random walk*; el valor está en predecir la volatilidad.

### 5. Entrenamiento y evaluación

El modelo tiene dos partes:

- **Centro** (rendimiento esperado): se comparan *random walk*, media histórica, AR(1) y *gradient boosting*. Gana el de menor Theil's U, que mide el error relativo al *random walk*.
- **Ancho** (volatilidad): se comparan la volatilidad móvil de 21 días, HAR-RV, GARCH(1,1)-t y *gradient boosting*. Gana el de menor QLIKE.

La evaluación usa **validación walk-forward** por año, de 2010 a 2026, con conjuntos purgados para que ningún dato futuro se filtre al entrenamiento. Los intervalos se **calibran** con los cuantiles empíricos de los errores, sin suponer normalidad. Los últimos seis meses se reservan como **prueba final** y no se tocan hasta el final.

### 6. Registro y despliegue

Cada entrenamiento genera una versión con los modelos, las métricas, un reporte legible y los metadatos necesarios para reproducirla: hash de los datos, versiones de las librerías, semilla y commit. La versión **solo se publica** si en la prueba final el intervalo de 95% cubre entre 90% y 100% y si la volatilidad pronosticada no es peor que la de la línea base ingenua. El servicio `modelo` detecta la versión nueva y la carga sin reiniciarse. Para evitar diferencias entre entrenamiento e inferencia, construye las variables con el mismo código que el entrenamiento.

### 7. Monitoreo

Cada pronóstico se guarda y, cuando llega su fecha, se compara con el precio real. El endpoint `/monitoring` reporta la cobertura móvil de las bandas y el error frente al *random walk*. Si la cobertura cae, es señal de reentrenar.

> 📷 *[Insertar captura del panel de monitoreo]*

---

## Resultados

Con 147,942 observaciones de 1963 a 2026, los campeones fueron la **media histórica** para el centro y el **gradient boosting** para la volatilidad.

- **Centro:** Theil's U de 0.9996 en validación y de 1.0000 en la prueba final. En la práctica equivale al *random walk*, como anticipaba el EDA.
- **Volatilidad:** mejora el QLIKE frente a la línea base (−0.125 en validación y −0.045 en la prueba final) y es mejor en 8 de las 11 emisoras.
- **Intervalos:** en la prueba final, la banda de 95% contuvo al precio real 94.0% de las veces, y la de 80%, cerca de 77%.

En la prueba final, otros candidatos salieron un poco mejor; por ejemplo, el GARCH tuvo mejor QLIKE. Aun así, los campeones se eligen solo con el walk-forward. Elegirlos con la prueba final la convertiría en un segundo conjunto de validación y haría optimistas las métricas reportadas.

---

## Cómo reproducirlo

Se necesita Docker con Compose v2, `make`, uv y una clave gratuita del API del BEA.

```bash
git clone https://github.com/marcoramonet/InterSect.git && cd InterSect
make env          # crea .env; agrega BEA_API_KEY
make data && make clean-data
make train        # ≈4 minutos
make run          # dashboard en :8050, API en :8000
```

---

## Limitaciones

- El PCE se publica con un mes de rezago, así que las últimas sesiones usan inflación extrapolada.
- El monitoreo detecta la degradación del modelo, pero el reentrenamiento todavía se lanza a mano.
- Once emisoras de gran capitalización no representan a todo el mercado.

---

## Conclusión

El análisis exploratorio anticipó que nadie le gana al *random walk* en la dirección del precio, y la evaluación lo confirmó. InterSect se diseñó en torno a ese resultado: su valor está en **cuantificar la incertidumbre** de forma confiable y medible.

Lo que convierte un notebook en un sistema son unos cuantos hábitos de MLOps. Cada etapa es un comando que se puede repetir. Cada modelo tiene una versión rastreable. Nada llega a producción sin pasar las compuertas. Cada pronóstico se compara con la realidad.

---

*Proyecto final de la materia Ciencia de Datos y sus Metodologías. Código y documentación en https://github.com/marcoramonet/InterSect.*
