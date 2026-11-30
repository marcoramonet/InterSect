from dash import Dash

from app.callbacks import register_callbacks
from app.config import SETTINGS
from app.layout import build_layout
from app.logging_setup import setup_logging


# Application factory: wires logging, layout and callbacks; used by gunicorn and __main__.
def create_app() -> Dash:
    setup_logging(SETTINGS.log_level)
    app = Dash(__name__, title="InterSect")
    app.layout = build_layout()
    register_callbacks(app)
    return app


app = create_app()
server = app.server

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8050, debug=False)
