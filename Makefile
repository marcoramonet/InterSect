COMPOSE ?= docker compose
SERVICES := api app
PY_PROJECTS := api app validacion limpieza EDA modelo
TEST_PROJECTS := api app validacion limpieza modelo
S ?=
DATA_ARGS ?=
TRAIN_ARGS ?=

.DEFAULT_GOAL := help
.PHONY: help env config build run run-logs pause unpause stop start down reset-db restart rebuild \
	ps logs health status urls mysql shell install test lint lint-fix dev-app dev-api fix-db-grants data validate clean-data eda \
	train model

help: ## Muestra esta ayuda
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2}'
	@echo "\nVariables: S=<servicio> (api|app|db) para restart/rebuild/logs/shell; NOCACHE=1 para build; DATA_ARGS=<flags> para data (ver: python -m api.fetch_data --help); TRAIN_ARGS=<flags> para train"

env: ## Crea .env desde .env.example si no existe
	@test -f .env && echo ".env ya existe" || (cp .env.example .env && echo ".env creado: edita contraseñas y POLYGON_API_KEY")

config: ## Valida compose/.env
	$(COMPOSE) config

build: ## Construye imágenes (NOCACHE=1 para forzar)
	$(COMPOSE) build $(if $(NOCACHE),--no-cache)

run: ## Construye y corre en segundo plano
	$(COMPOSE) up -d --build
	@$(MAKE) --no-print-directory urls

run-logs: ## Construye y corre con logs en pantalla
	$(COMPOSE) up --build

pause: ## Pausa (congela procesos)
	$(COMPOSE) pause

unpause: ## Reanuda tras pausa
	$(COMPOSE) unpause

stop: ## Detiene (conserva contenedores y datos)
	$(COMPOSE) stop

start: ## Inicia tras detener
	$(COMPOSE) start

down: ## Elimina contenedores (conserva datos)
	$(COMPOSE) down

reset-db: ## DESTRUCTIVO: elimina contenedores y la base de datos
	@read -p "Esto borra TODOS los datos. ¿Continuar? [y/N] " a; [ "$$a" = "y" ] || [ "$$a" = "Y" ] || (echo "Cancelado"; exit 1)
	$(COMPOSE) down -v

restart: ## Reinicia servicios (S=app|api|db, por defecto todos)
	$(COMPOSE) restart $(S)

rebuild: ## Reconstruye y levanta un servicio (S=app|api|db, por defecto todos)
	$(COMPOSE) up -d --build $(S)

ps: ## Estado de los contenedores
	$(COMPOSE) ps

logs: ## Logs en vivo (S=servicio opcional)
	$(COMPOSE) logs -f $(S)

health: ## Salud de la API
	curl -s localhost:8000/health; echo

status: ## Frescura de datos
	curl -s localhost:8000/status; echo

urls: ## Muestra URLs del dashboard y la API
	@echo "Dashboard: http://localhost:8050"; echo "API docs:  http://localhost:8000/docs"

mysql: ## Consola MySQL
	$(COMPOSE) exec db sh -c 'mysql -u"$$MYSQL_USER" -p"$$MYSQL_PASSWORD" "$$MYSQL_DATABASE"'

shell: ## Shell en un servicio (S=api por defecto)
	$(COMPOSE) exec $(or $(S),api) sh

install: ## uv sync en api, app, validacion, limpieza y EDA
	@for d in $(PY_PROJECTS); do (cd $$d && uv sync) || exit 1; done

test: ## uv run pytest en api, app, validacion y limpieza
	@for d in $(TEST_PROJECTS); do (cd $$d && uv run pytest) || exit 1; done

lint: ## ruff check en api, app, validacion, limpieza y EDA
	@for d in $(PY_PROJECTS); do (cd $$d && uv run ruff check .) || exit 1; done

lint-fix: ## ruff check --fix en api, app, validacion, limpieza y EDA
	@for d in $(PY_PROJECTS); do (cd $$d && uv run ruff check . --fix) || exit 1; done

dev-app: ## Dashboard sin Docker (API en localhost:8000)
	cd app && API_URL=http://localhost:8000 uv run python -m app.main

dev-api: ## API sin Docker (levanta db primero)
	$(COMPOSE) up -d db
	cd api && uv run uvicorn api.main:app --reload --port 8000

data: ## Descarga datos a las BDs por fuente y exporta CSV a ./data/raw (opciones: DATA_ARGS="--full --sources yfinance")
	$(COMPOSE) up -d --wait db
	$(COMPOSE) run --rm --no-deps --build -v "$(CURDIR)/data:/srv/data" api python -m api.fetch_data $(DATA_ARGS)

validate: ## Valida data/raw/*.csv con pandera; reporte en data/validacion/reporte.json
	cd validacion && uv run python validar_datos.py

clean-data: ## Limpia e imputa data/raw → data/interim y valida el resultado
	cd limpieza && uv run python limpiar_datos.py
	cd validacion && uv run python validar_datos.py --data ../data/interim --report ../data/interim/validacion_reporte.json

eda: ## Ejecuta los notebooks de EDA/ en USD reales (requiere make data con BEA_API_KEY y make clean-data) y exporta HTML a EDA/reportes
	cd EDA && uv sync -q && uv run python -m ipykernel install --sys-prefix --name intersect-eda --display-name "InterSect EDA (uv)" >/dev/null
	cd EDA && for nb in 0*.ipynb; do uv run jupyter nbconvert --to notebook --execute --inplace \
		--ExecutePreprocessor.kernel_name=intersect-eda --ExecutePreprocessor.timeout=600 $$nb || exit 1; done
	cd EDA && uv run jupyter nbconvert --to html --output-dir reportes 0*.ipynb

train: ## Entrena y evalúa el modelo (walk-forward + holdout) en contenedor → ./modelos; promueve si pasa las compuertas (TRAIN_ARGS="--force")
	mkdir -p modelos
	$(COMPOSE) run --rm --no-deps --build -e GIT_SHA=$$(git rev-parse --short HEAD) \
		modelo python -m modelo.entrenar $(TRAIN_ARGS)

model: ## Versión en producción, campeones y compuertas (requiere make run)
	@curl -s localhost:8000/model | python3 -c "import json,sys; d=json.load(sys.stdin); m=d.get('metadata',{}); \
		print(json.dumps({'version': d.get('version'), 'detalle': d.get('detail'), 'campeones': m.get('campeones'), \
		'compuertas': m.get('compuertas')}, indent=2, ensure_ascii=False))"

fix-db-grants: ## Crea bases/permisos faltantes en un volumen MySQL existente
	$(COMPOSE) up -d db
	$(COMPOSE) exec -T db sh -c 'mysql -uroot -p"$$MYSQL_ROOT_PASSWORD"' < db/init/000_databases_existing_volume.sql
	@echo "Listo. Ahora ejecuta: make run"
