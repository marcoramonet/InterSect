from dash import Dash, html

from app.callbacks import register_callbacks
from app.config import SETTINGS
from app.layout import build_forecast_page, build_layout, build_root
from app.logging_setup import setup_logging


# Application factory: wires logging, layout and callbacks; used by gunicorn and __main__.
# The root layout routes by URL (dashboard at /, forecasts at /pronostico); validation_layout lists
# every page so Dash can validate callbacks whose components are not on screen yet.
def create_app() -> Dash:
    setup_logging(SETTINGS.log_level)
    app = Dash(__name__, title="InterSect")
    app.layout = build_root()
    app.validation_layout = html.Div([build_root(), build_layout(), build_forecast_page()])
    register_callbacks(app)
    return app


app = create_app()
server = app.server

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8050, debug=False)
