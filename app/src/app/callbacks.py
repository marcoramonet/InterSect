from datetime import UTC, date, datetime

import requests
from dash import Dash, Input, Output, Patch, State, ctx, html, no_update
from loguru import logger

from app import api_client
from app.figures import (
    correlation_heatmap,
    empty_figure,
    forecast_fan,
    microscope_figure,
    monitoring_figure,
    pin_to_latest,
    rolling_figure,
    timeline_figure,
    to_pct,
)
from app.indicator_info import info_for
from app.layout import FORECAST_PATH, build_forecast_page, build_layout

LIVE_SOURCES = {"finnhub"}


# Renders an ISO UTC timestamp as local "HH:MM:SS (hace Ns)"; "—" when missing.
def fmt_poll(iso: str | None) -> str:
    if not iso:
        return "—"
    t = datetime.fromisoformat(iso)
    age = int((datetime.now(UTC) - t).total_seconds())
    return f'{t.astimezone().strftime("%H:%M:%S")} (hace {age}s)'


# Converts the two year inputs into ISO date bounds (swapped if reversed, clamped to sane values).
def year_window(y0, y1) -> tuple[str, str]:
    y0 = int(y0 or 2018); y1 = int(y1 or date.today().year)
    y0, y1 = min(y0, y1), max(y0, y1)
    return f"{y0}-01-01", f"{y1}-12-31"


# Model card: version, champions, holdout metrics (averaged over horizons) and promotion gates.
def model_card(model: dict, fc: dict) -> html.Div:
    meta, met = model["metadata"], model["metricas"]
    centro, vol = meta["campeones"]["centro"], meta["campeones"]["volatilidad"]
    hold = met["holdout"]["promedio_h"]
    cob = met["cobertura_holdout"]
    avg = lambda lvl: sum(v[lvl]["cobertura"] for v in cob.values()) / len(cob)  # noqa: E731
    gates = " · ".join(f'{"✅" if g["ok"] else "❌"} {k}' for k, g in meta["compuertas"].items())
    pce = " · PCE extrapolado (inflación aún sin publicar)" if fc.get("pce_extrapolado") else ""
    return html.Div([
        html.H4(f'Modelo {model["version"]}'),
        html.Span(f"Centro: {centro}", className="tag"), " ",
        html.Span(f"Volatilidad: {vol}", className="tag"),
        html.P(f'Holdout desde {meta["inicio_holdout"]}: Theil\'s U vs random walk '
               f'{hold["centro"][centro]["theil_u"]:.4f} · dirección {hold["centro"][centro]["direccion"]:.1%} · '
               f'ΔQLIKE vs Vol21 {hold["volatilidad"][vol]["qlike_vs_vol21"]:+.4f} · '
               f'cobertura 80% {avg("80"):.1%} · 95% {avg("95"):.1%}'),
        html.P(f'Compuertas: {gates} · origen {fc["ts_origen"]} · precio base '
               f'{fc["precio_base"]:,.2f} {fc["unidad"]}{pce}'),
    ], className="card")


# Page for a URL path (trailing slash tolerated): forecast page or the main dashboard.
def page_for(pathname: str | None):
    if (pathname or "/").rstrip("/") == FORECAST_PATH:
        return build_forecast_page()
    return build_layout()


# Summary table of every symbol's forecast: central price (and % vs last close) and 95% range at h = 1 and H.
def forecast_table(forecasts: list[dict]) -> html.Table | html.Span:
    if not forecasts:
        return html.Span("Sin pronósticos disponibles.", style={"color": "var(--muted)"})
    H = max(p["h"] for fc in forecasts for p in fc["puntos"])
    horizons = sorted({1, H})
    head = ["Emisora", "Origen", "Último cierre"]
    for h in horizons:
        head += [f"Central a {h} {'sesiones' if h > 1 else 'sesión'}", f"Rango 95% a {h}"]
    head.append("σ diaria")
    rows = []
    for fc in sorted(forecasts, key=lambda f: f["symbol"]):
        pts = {p["h"]: p for p in fc["puntos"]}
        base = fc["precio_base"]
        cells = [html.Td(fc["symbol"], className="sym"), html.Td(str(fc["ts_origen"])), html.Td(f"{base:,.2f}")]
        for h in horizons:
            p = pts[h]
            chg = (p["centro"] / base - 1) * 100
            cells += [html.Td([f'{p["centro"]:,.2f} ',
                               html.Span(f"({chg:+.2f}%)", className="up" if chg >= 0 else "down")]),
                      html.Td(f'{p["lo95"]:,.2f} – {p["hi95"]:,.2f}')]
        cells.append(html.Td(f'{pts[1]["sigma"] * 100:.2f}%'))
        rows.append(html.Tr(cells))
    return html.Table([html.Thead(html.Tr([html.Th(c) for c in head])), html.Tbody(rows)],
                      className="fc-table")


# Registers all callbacks on the app; each reads from api_client and renders via figures.
def register_callbacks(app: Dash) -> None:
    # Router: /pronostico renders the forecast page; any other path, the dashboard.
    @app.callback(Output("page-content", "children"), Input("url", "pathname"))
    def render_page(pathname):
        return page_for(pathname)

    # Loads the available sources once and selects the default (single selection).
    @app.callback(Output("source", "options"), Output("source", "value"),
                  Input("tick", "n_intervals"), State("source", "value"))
    def populate_sources(_, current):
        if current:
            return no_update, no_update
        try:
            data = api_client.fetch_sources()
        except requests.RequestException:
            logger.exception("Cannot load sources")
            return no_update, no_update
        return [{"label": s["label"], "value": s["name"]} for s in data["sources"]], data["default"]

    # Loads the indicator catalog of the active source and seeds dropdown options/defaults.
    @app.callback(
        Output("symbols", "options"), Output("symbols", "value"),
        Output("rolling-a", "options"), Output("rolling-a", "value"),
        Output("rolling-b", "options"), Output("rolling-b", "value"),
        Input("tick", "n_intervals"), Input("source", "value"), State("symbols", "value"),
        prevent_initial_call=False,
    )
    def populate_controls(_, source, current):
        if not source or (current and ctx.triggered_id != "source"):
            return (no_update,) * 6
        try:
            inds = api_client.fetch_indicators(source)
        except requests.RequestException:
            logger.exception("Cannot load indicators")
            return (no_update,) * 6
        opts = [{"label": f'{i["symbol"]} · {i["name"]}', "value": i["symbol"]} for i in inds]
        syms = [i["symbol"] for i in inds]
        if not syms:
            return no_update, no_update, no_update, no_update, no_update, no_update
        return opts, syms[:4], opts, syms[0], opts, syms[min(1, len(syms) - 1)]

    # Redraws the multi-axis timeline for the selected window; refreshed by the interval tick.
    @app.callback(Output("timeline", "figure"), Input("symbols", "value"), Input("year-start", "value"),
                  Input("year-end", "value"), Input("tick", "n_intervals"),
                  Input("pin-latest", "n_clicks"), Input("source", "value"), Input("view-mode", "value"),
                  State("timeline", "relayoutData"))
    def update_timeline(symbols, y0, y1, _, pin_clicks, source, view, relayout):
        if not symbols or not source:
            return empty_figure("Selecciona al menos un indicador.")
        pinned = (pin_clicks or 0) % 2 == 1
        tick = ctx.triggered_id == "tick"
        try:
            series = api_client.fetch_series(symbols, *year_window(y0, y1), source=source)
        except requests.RequestException:
            logger.exception("Series fetch failed")
            return no_update if tick else empty_figure("API no disponible.", "timeline")
        if tick and series:
            patch = Patch()
            for i, s in enumerate(series):
                patch["data"][i]["x"] = s["ts"]
                patch["data"][i]["y"] = to_pct(s["values"]) if view == "pct" else s["values"]
            return patch
        fig = timeline_figure(series, view)
        return pin_to_latest(fig, relayout) if pinned else fig

    # Toggles the pin button's label/colour.
    @app.callback(Output("pin-latest", "children"), Output("pin-latest", "className"), Input("pin-latest", "n_clicks"))
    def update_pin_button(n):
        on = (n or 0) % 2 == 1
        return ("Fijado a datos recientes ✓" if on else "Fijar a datos recientes"), ("btn active" if on else "btn")

    # Redraws the correlation heatmap for the selected symbols/window/mode.
    @app.callback(Output("heatmap", "figure"), Input("symbols", "value"), Input("year-start", "value"),
                  Input("year-end", "value"), Input("mode", "value"), Input("tick", "n_intervals"), Input("source", "value"))
    def update_heatmap(symbols, y0, y1, mode, _, source):
        if not source or not symbols or len(symbols) < 2:
            return empty_figure("Selecciona al menos dos indicadores.")
        revision = f"{source}|{sorted(symbols)}|{y0}|{y1}|{mode}"
        try:
            return correlation_heatmap(api_client.fetch_matrix(symbols, *year_window(y0, y1), mode, source), mode, revision)
        except requests.RequestException:
            logger.exception("Matrix fetch failed")
            return no_update if ctx.triggered_id == "tick" else empty_figure("API no disponible. Reintentando…")

    # Redraws rolling correlation for the A/B pair over the window.
    @app.callback(Output("rolling", "figure"), Input("rolling-a", "value"), Input("rolling-b", "value"),
                  Input("window", "value"), Input("year-start", "value"), Input("year-end", "value"),
                  Input("mode", "value"), Input("tick", "n_intervals"), Input("source", "value"))
    def update_rolling(a, b, window, y0, y1, mode, _, source):
        if not source or not a or not b or a == b:
            return empty_figure("Elige dos series distintas.")
        window = int(window or 60)
        try:
            data = api_client.fetch_rolling(a, b, window, *year_window(y0, y1), mode, source)
            return rolling_figure(a, b, window, data, f"{source}|{a}|{b}|{window}|{y0}|{y1}|{mode}")
        except requests.RequestException:
            logger.exception("Rolling fetch failed")
            return empty_figure("API no disponible. Reintentando…")

    # Renders a card (title, industry, description) per selected indicator in the left panel.
    @app.callback(Output("indicator-panel", "children"), Input("symbols", "value"), State("source", "value"))
    def update_indicator_panel(symbols, source):
        if not symbols:
            return html.P("Selecciona indicadores para ver su descripción.", style={"color": "var(--muted)"})
        try:
            names = {i["symbol"]: i["name"] for i in api_client.fetch_indicators(source)}
        except requests.RequestException:
            names = {}
        cards = []
        for s in symbols:
            info = info_for(s)
            cards.append(html.Div([
                html.H4(f'{s} · {names.get(s, s)}'),
                html.Span(info["industry"], className="tag"),
                html.P(info["description"]),
            ], className="card"))
        return cards

    # Shows data freshness per source from /status.
    @app.callback(Output("status", "children"), Input("tick", "n_intervals"), Input("source", "value"))
    def update_status(_, source):
        st = api_client.fetch_status(source)
        if not st:
            return "API no disponible."
        parts = [f'{k}: {v["rows"]} filas' for k, v in st.get("sources", {}).items()]
        return (f'Fuente: {source} · Último dato: {st.get("latest")} · '
                f'Última actualización: {fmt_poll(st.get("last_poll"))} · '
                f'{" · ".join(parts) or "sin datos aún (cargando histórico)"}')

    # Live quotes strip: last price and change vs previous session for the selected symbols.
    @app.callback(Output("quotes", "children"), Input("tick", "n_intervals"), Input("symbols", "value"),
                  Input("source", "value"))
    def update_quotes(_, symbols, source):
        if not symbols or not source:
            return None
        try:
            data = {q["symbol"]: q for q in api_client.fetch_quotes(symbols, source)}
        except requests.RequestException:
            return html.Span("Cotizaciones no disponibles.", style={"color": "var(--muted)"})
        cards = []
        for s in symbols:
            q = data.get(s)
            if not q:
                continue
            ch = q["change_pct"]
            tone = "flat" if ch is None else ("up" if ch >= 0 else "down")
            cards.append(html.Div([
                html.Div(s, className="sym"),
                html.Div(f'{q["price"]:,.4f}', className="px"),
                html.Div("—" if ch is None else f'{ch:+.3f}%', className=f"chg {tone}"),
                html.Div(str(q["ts"]), className="qts"),
            ], className="quote"))
        return html.Div(cards, style={"display": "flex", "gap": "8px", "flexWrap": "wrap"})

    # Fills the microscope's single-indicator dropdown from the active source's catalog.
    @app.callback(Output("micro-symbol", "options"), Output("micro-symbol", "value"),
                  Input("source", "value"), State("micro-symbol", "value"))
    def populate_micro(source, current):
        if not source:
            return no_update, no_update
        try:
            syms = [i["symbol"] for i in api_client.fetch_indicators(source)]
        except requests.RequestException:
            return no_update, no_update
        return syms, (current if current in syms else (syms[0] if syms else None))

    # Live readout + zoomed chart of one symbol; samples are recorded at every backend poll.
    @app.callback(Output("micro-readout", "children"), Output("microscope", "figure"),
                  Input("tick", "n_intervals"), Input("micro-symbol", "value"), Input("micro-window", "value"),
                  Input("micro-zoom", "value"), Input("source", "value"), Input("micro-view", "value"))
    def update_microscope(_, symbol, minutes, zoom, source, view):
        if not symbol or not source:
            return None, empty_figure("Selecciona un indicador.")
        try:
            data = api_client.fetch_ticks(symbol, minutes or None, source)
        except requests.RequestException:
            return no_update, no_update
        vals = to_pct(data["v"]) if view == "pct" else data["v"]
        sfx = "%" if view == "pct" else ""
        if vals:
            d = vals[-1] - vals[-2] if len(vals) > 1 else 0.0
            tone = "up" if d > 0 else "down" if d < 0 else "flat"
            readout = [html.Span(f"{vals[-1]:,.4f}{sfx}", className="micro-px"),
                       html.Span(f'{"▲" if d > 0 else "▼" if d < 0 else "■"} {d:+.4f}{sfx}', className=f"micro-d {tone}"),
                       html.Span(f"{len(vals)} muestras · min {min(vals):,.4f}{sfx} · max {max(vals):,.4f}{sfx}",
                                 className="micro-meta")]
        else:
            readout = html.Span("Sin muestras en vivo todavía para esta fuente.", className="micro-meta")
        return readout, microscope_figure(symbol, data, zoom or 1, f"{source}|{symbol}|{minutes}|{zoom}|{view}", view)

    # Fills the forecast symbol dropdown (the model is trained on yfinance, the default source).
    @app.callback(Output("fc-symbol", "options"), Output("fc-symbol", "value"),
                  Input("fc-tick", "n_intervals"), State("fc-symbol", "value"))
    def populate_forecast(_, current):
        if current:
            return no_update, no_update
        try:
            syms = [i["symbol"] for i in api_client.fetch_indicators()]
        except requests.RequestException:
            return no_update, no_update
        return syms, (syms[0] if syms else None)

    # Table with every symbol's forecast; refreshed every minute.
    @app.callback(Output("fc-table", "children"), Input("fc-symbol", "options"), Input("fc-tick", "n_intervals"))
    def update_forecast_table(symbols, _):
        if not symbols:
            return html.Span("Cargando emisoras…", style={"color": "var(--muted)"})
        forecasts = []
        for sym in symbols:
            try:
                forecasts.append(api_client.fetch_forecast(sym))
            except requests.RequestException as e:
                return html.Span(api_client.error_detail(e), style={"color": "var(--muted)"})
        return forecast_table(forecasts)

    # Forecast cone, model card and coverage monitoring; refreshed every minute.
    @app.callback(Output("fc-card", "children"), Output("forecast", "figure"), Output("monitoring", "figure"),
                  Input("fc-symbol", "value"), Input("fc-h", "value"), Input("fc-tick", "n_intervals"))
    def update_forecast(symbol, h, _):
        if not symbol:
            return None, empty_figure("Selecciona una emisora."), empty_figure("")
        try:
            fc = api_client.fetch_forecast(symbol)
            model = api_client.fetch_model()
            mon = api_client.fetch_monitoring(symbol, h)
        except requests.RequestException as e:
            msg = api_client.error_detail(e)
            return (html.Span(msg, style={"color": "var(--muted)"}),
                    empty_figure(msg, "forecast"), empty_figure("", "monitoring"))
        rev = f"{symbol}|{h}"
        return model_card(model, fc), forecast_fan(fc, rev), monitoring_figure(mon, rev)

    # Auto-pins the timeline to recent data when a live source is selected (and unpins otherwise).
    @app.callback(Output("pin-latest", "n_clicks"), Input("source", "value"), prevent_initial_call=True)
    def auto_pin(source):
        return 1 if source in LIVE_SOURCES else 0
