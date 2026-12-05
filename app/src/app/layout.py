from datetime import date

from dash import dcc, html

from app.config import SETTINGS

VIEW_OPTIONS = [{"label": "Precio (USD)", "value": "price"}, {"label": "% diferencia", "value": "pct"}]


# Builds the static page skeleton; options are filled by callbacks.populate_controls.
def build_layout() -> html.Div:
    year_input = lambda id_, value: dcc.Input(  # noqa: E731
        id=id_, type="number", value=value, min=1990, max=2100, step=1, debounce=True,
        style={"width": "90px"},
    )
    main = html.Div([
        html.Div([
            html.H1("InterSect · Correlación de indicadores de mercado"),
            html.A("Ver pronósticos ↗", id="open-forecast", href=FORECAST_PATH, target="_blank", className="btn"),
        ], style={"display": "flex", "alignItems": "center", "justifyContent": "space-between", "gap": "16px"}),
        html.Div([html.Label("Fuente de datos"),
                  dcc.RadioItems(id="source", inline=True, options=[], value=None,
                                 inputStyle={"marginLeft": "12px", "marginRight": "4px"})],
                 style={"marginBottom": "10px"}),
        html.Div([
            html.Div([html.Label("Indicadores"),
                      dcc.Dropdown(id="symbols", multi=True, placeholder="Selecciona indicadores")],
                     style={"flex": "3"}),
            html.Div([html.Label("Años (inicio – fin)"),
                      html.Div([year_input("year-start", SETTINGS.first_year), " – ",
                                year_input("year-end", date.today().year)])]),
            html.Div([html.Label("Correlación sobre"),
                      dcc.RadioItems(id="mode", value="returns", inline=True, options=[
                          {"label": "Retornos diarios", "value": "returns"},
                          {"label": "Precios", "value": "prices"}])]),
        ], style={"display": "flex", "gap": "24px", "alignItems": "flex-end"}),
        html.Div(id="quotes", style={"marginTop": "10px"}),
        html.Div([
            html.Button("Fijar a datos recientes", id="pin-latest", n_clicks=0, className="btn"),
            dcc.RadioItems(id="view-mode", value="price", inline=True, options=VIEW_OPTIONS,
                           inputStyle={"marginLeft": "12px", "marginRight": "4px"}),
        ], style={"display": "flex", "gap": "16px", "alignItems": "center"}),
        dcc.Graph(id="timeline"),
        html.H3("Microscopio"),
        html.Div([
            html.Div([html.Label("Indicador"), dcc.Dropdown(id="micro-symbol", clearable=False)],
                     style={"flex": "1", "minWidth": "180px"}),
            html.Div([html.Label("Ventana"),
                      dcc.RadioItems(id="micro-window", value=15, inline=True, options=[
                          {"label": "5 min", "value": 5}, {"label": "15 min", "value": 15},
                          {"label": "1 h", "value": 60}, {"label": "Todo", "value": 0}])]),
            html.Div([html.Label("Mostrar"),
                      dcc.RadioItems(id="micro-view", value="price", inline=True, options=VIEW_OPTIONS)]),
            html.Div([html.Label("Zoom vertical"),
                      dcc.Slider(id="micro-zoom", min=1, max=20, step=1, value=1,
                                 marks={1: "1x", 5: "5x", 10: "10x", 20: "20x"})],
                     style={"flex": "1", "minWidth": "220px"}),
        ], style={"display": "flex", "gap": "24px", "alignItems": "flex-end", "flexWrap": "wrap"}),
        html.Div(id="micro-readout", className="micro-readout"),
        dcc.Graph(id="microscope"),
        html.H3("Correlación"),
        dcc.Graph(id="heatmap"),
        html.Div([
            html.Div([html.Label("Serie A"), dcc.Dropdown(id="rolling-a", clearable=False)], style={"flex": "1"}),
            html.Div([html.Label("Serie B"), dcc.Dropdown(id="rolling-b", clearable=False)], style={"flex": "1"}),
            html.Div([html.Label("Ventana (días)"),
                      dcc.Input(id="window", type="number", value=60, min=5, max=500, debounce=True)]),
        ], style={"display": "flex", "gap": "24px", "alignItems": "flex-end"}),
        dcc.Graph(id="rolling"),
        html.P(id="status"),
        dcc.Interval(id="tick", interval=SETTINGS.refresh_seconds * 1000),
    ], style={"flex": "1", "minWidth": "0"})
    sidebar = html.Div(id="indicator-panel", style={
        "width": "280px", "flexShrink": "0", "position": "sticky", "top": "20px",
        "alignSelf": "flex-start", "maxHeight": "95vh", "overflowY": "auto"})
    return html.Div([sidebar, main], style=PAGE_STYLE)


PAGE_STYLE = {"display": "flex", "gap": "24px", "maxWidth": "1600px", "margin": "20px auto",
              "padding": "0 20px", "fontFamily": "Inter, -apple-system, Segoe UI, Arial, sans-serif",
              "color": "var(--text)"}
FORECAST_PATH = "/pronostico"


# Forecast page (opened in a new window from the dashboard): all-symbol table, cone, model card, monitoring.
def build_forecast_page() -> html.Div:
    main = html.Div([
        html.H1("InterSect · Pronósticos del modelo"),
        html.P("Precio nominal pronosticado a 1–5 sesiones con intervalos de 80% y 95%. "
               "Se actualiza cada minuto.", style={"color": "var(--muted)"}),
        html.H3("Todas las emisoras"),
        html.Div(id="fc-table"),
        html.H3("Detalle por emisora"),
        html.Div([
            html.Div([html.Label("Emisora"), dcc.Dropdown(id="fc-symbol", clearable=False)],
                     style={"flex": "1", "minWidth": "180px"}),
            html.Div([html.Label("Monitoreo a"),
                      dcc.RadioItems(id="fc-h", value=1, inline=True, options=[
                          {"label": "1 sesión", "value": 1}, {"label": "5 sesiones", "value": 5}],
                          inputStyle={"marginLeft": "12px", "marginRight": "4px"})]),
        ], style={"display": "flex", "gap": "24px", "alignItems": "flex-end", "flexWrap": "wrap"}),
        html.Div(id="fc-card", style={"marginTop": "10px"}),
        dcc.Graph(id="forecast"),
        dcc.Graph(id="monitoring"),
        dcc.Interval(id="fc-tick", interval=60_000),
    ], style={"flex": "1", "minWidth": "0"})
    return html.Div([main], style=PAGE_STYLE)


# Root: the URL decides which page is rendered (callbacks.render_page).
def build_root() -> html.Div:
    return html.Div([dcc.Location(id="url"), html.Div(id="page-content")])
