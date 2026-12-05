import re

import pandas as pd
import plotly.graph_objects as go

from app.axes import SERIES_PALETTE, assign_axes, build_axis_layout

BASE = {"template": "plotly_dark", "paper_bgcolor": "rgba(0,0,0,0)", "plot_bgcolor": "rgba(0,0,0,0)",
        "font": {"color": "#e6ebf5"},
        "hoverlabel": {"bgcolor": "#1a2540", "bordercolor": "#38bdf8", "font": {"color": "#e6ebf5", "size": 13}}}
GRID = "#26324d"
DIVERGING = [[0, "#fb7185"], [0.5, "#131c2e"], [1, "#38bdf8"]]


# Builds an empty figure with a centered message; used for errors/no data.
def empty_figure(message: str, uirevision: str | None = None) -> go.Figure:
    fig = go.Figure()
    fig.add_annotation(text=message, showarrow=False, font={"size": 16})
    fig.update_layout(**BASE, xaxis={"visible": False}, yaxis={"visible": False},
                      uirevision=uirevision)
    return fig


# Re-applies zoom ranges from a dcc.Graph relayoutData dict onto a figure (reset on autorange).
def apply_relayout(fig: go.Figure, relayout: dict | None) -> go.Figure:
    ranges: dict[str, list] = {}
    for key, val in (relayout or {}).items():
        m = re.fullmatch(r"([xy]axis\d*)\.(range|autorange|range\[[01]\])", key)
        if not m:
            continue
        name, attr = m.groups()
        if attr == "autorange":
            ranges.pop(name, None)
        elif attr == "range":
            ranges[name] = list(val)
        else:
            ranges.setdefault(name, [None, None])[int(attr[6])] = val
    for name, rng in ranges.items():
        if None not in rng and name in fig.layout:
            fig.layout[name].update(range=rng, autorange=False)
    return fig


# Moves the x-axis so it ends at the latest data point, keeping the zoomed width (or default_days).
def pin_to_latest(fig: go.Figure, relayout: dict | None, default_days: int = 90) -> go.Figure:
    xs = [pd.Timestamp(t) for tr in fig.data if tr.x is not None and len(tr.x) for t in (tr.x[-1],)]
    if not xs:
        return fig
    latest = max(xs)
    r = relayout or {}
    rng = r.get("xaxis.range") or [r.get("xaxis.range[0]"), r.get("xaxis.range[1]")]
    try:
        width = pd.Timestamp(rng[1]) - pd.Timestamp(rng[0])
    except (TypeError, ValueError):
        width = pd.Timedelta(days=default_days)
    if not width > pd.Timedelta(0):
        width = pd.Timedelta(days=default_days)
    fig.update_xaxes(range=[latest - width, latest], autorange=False)
    return fig


# Percent change relative to the first valid value (None stays None).
def to_pct(values: list) -> list:
    base = next((v for v in values if v is not None), None)
    if not base:
        return [None] * len(values)
    return [None if v is None else (v / base - 1) * 100 for v in values]


# Multi-axis timeline: one y-axis per unit (color-coded), one trace per series.
def timeline_figure(series: list[dict], view: str = "price") -> go.Figure:
    if not series:
        return empty_figure("Sin datos para la ventana seleccionada.", "timeline")
    pct = view == "pct"
    units = ["%" if pct else s["unit"] for s in series]
    axes = assign_axes(units)
    fig = go.Figure()
    for i, s in enumerate(series):
        idx = axes[units[i]]
        fig.add_trace(go.Scatter(
            x=s["ts"], y=to_pct(s["values"]) if pct else s["values"], name=f'{s["symbol"]} ({units[i]})', mode="lines",
            line={"color": SERIES_PALETTE[i % len(SERIES_PALETTE)], "width": 1.6},
            yaxis="y" if idx == 1 else f"y{idx}",
        ))
    axis_layout, domain = build_axis_layout(axes)
    fig.update_layout(
        **BASE, hovermode="x unified", height=560, xaxis={"domain": domain, "uirevision": "timeline"},
        legend={"orientation": "h", "y": -0.15}, margin={"t": 30}, uirevision="timeline", **axis_layout,
    )
    return fig


# Pearson correlation heatmap with values annotated; fed by api_client.fetch_matrix.
def correlation_heatmap(matrix: pd.DataFrame, mode: str, revision: str | None = None) -> go.Figure:
    if matrix.empty:
        return empty_figure("Selecciona al menos dos indicadores.")
    fig = go.Figure(go.Heatmap(
        z=matrix.values, x=matrix.columns, y=matrix.index, zmin=-1, zmax=1, colorscale=DIVERGING,
        text=matrix.round(2).values, texttemplate="%{text}", colorbar={"title": "ρ"},
    ))
    label = "retornos diarios" if mode == "returns" else "precios"
    fig.update_layout(**BASE, title=f"Matriz de correlación ({label})",
                      yaxis={"autorange": "reversed"}, height=520, uirevision=revision)
    return fig


# Rolling correlation line between two symbols, fixed to [-1, 1].
def rolling_figure(a: str, b: str, window: int, data: dict, revision: str | None = None) -> go.Figure:
    if not data["ts"]:
        return empty_figure("Datos insuficientes para la correlación móvil.")
    fig = go.Figure(go.Scatter(x=data["ts"], y=data["values"], mode="lines", line={"color": "#38bdf8", "width": 2}))
    fig.add_hline(y=0, line_dash="dot", line_color="#8b97b1")
    fig.update_layout(**BASE, title=f"Correlación móvil {a} vs {b} ({window} días)",
                      yaxis={"range": [-1.05, 1.05], "title": "ρ"}, height=360, uirevision=revision)
    return fig


# Zoomed live view of one symbol: samples recorded at each poll, y-range tightened by `zoom`.
def microscope_figure(symbol: str, data: dict, zoom: float, revision: str, view: str = "price") -> go.Figure:
    if not data["t"]:
        return empty_figure("Esperando muestras en vivo (se registra una por actualización)…", revision)
    ts = pd.to_datetime(data["t"], utc=True).tz_convert(None)
    pct = view == "pct"
    ys = to_pct(data["v"]) if pct else data["v"]
    lo, hi = min(ys), max(ys)
    center = (lo + hi) / 2
    half = max((hi - lo) / 2 * 1.15, abs(center) * 1e-5) / max(zoom, 1)
    fig = go.Figure(go.Scatter(
        x=ts, y=ys, mode="lines+markers", line={"color": "#38bdf8", "width": 2, "shape": "hv"},
        marker={"size": 6, "color": "#818cf8"}, name=symbol, hovertemplate="%{y:,.4f}" + ("%" if pct else "") + "<extra></extra>",
    ))
    fig.update_layout(**BASE, height=380, hovermode="x unified", uirevision=revision, showlegend=False,
                      title=f"Microscopio · {symbol}", margin={"t": 50},
                      xaxis={"tickformat": "%H:%M:%S", "hoverformat": "%H:%M:%S", "title": "Hora (UTC)"},
                      yaxis={"range": [center - half, center + half], "tickformat": ",.4f", "title": "Variación (%)" if pct else "Precio",
                             "ticksuffix": "%" if pct else ""})
    return fig


# Forecast cone: recent nominal closes + central path and 80/95% bands for h = 1..H sessions.
def forecast_fan(data: dict, revision: str | None = None) -> go.Figure:
    pts = data["puntos"]
    hist = data["historia"]
    x = [data["ts_origen"]] + [p["ts_objetivo"] for p in pts]
    base = data["precio_base"]
    band = lambda key: [base] + [p[key] for p in pts]  # noqa: E731
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=hist["ts"], y=hist["values"], mode="lines", name="Precio de cierre",
                             line={"color": "#e6ebf5", "width": 1.6}))
    for lvl, alpha in (("95", 0.16), ("80", 0.30)):
        fig.add_trace(go.Scatter(x=x, y=band(f"hi{lvl}"), mode="lines", line={"width": 0},
                                 showlegend=False, hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=x, y=band(f"lo{lvl}"), mode="lines", line={"width": 0}, fill="tonexty",
                                 fillcolor=f"rgba(56, 189, 248, {alpha})", name=f"Intervalo {lvl}%",
                                 customdata=band(f"hi{lvl}"),
                                 hovertemplate=f"{lvl}%: %{{y:,.2f}} – %{{customdata:,.2f}}<extra></extra>"))
    fig.add_trace(go.Scatter(x=x, y=band("centro"), mode="lines+markers", name="Pronóstico central",
                             line={"color": "#38bdf8", "width": 2, "dash": "dot"}, marker={"size": 5},
                             hovertemplate="%{y:,.2f}<extra>central</extra>"))
    fig.update_layout(**BASE, height=460, hovermode="x unified", uirevision=revision, margin={"t": 50},
                      title=f'Pronóstico {data["symbol"]} · {len(pts)} sesiones · {data["unidad"]}',
                      legend={"orientation": "h", "y": -0.15}, yaxis={"title": data["unidad"], "tickformat": ",.2f"})
    return fig


# Rolling coverage of the 80/95% intervals: holdout (offline) and live forecasts vs nominal targets.
def monitoring_figure(mon: dict, revision: str | None = None) -> go.Figure:
    fig = go.Figure()
    styles = {"offline": ("Holdout", "solid"), "online": ("En vivo", "dot")}
    for key, (label, dash) in styles.items():
        d = mon.get(key) or {}
        if not d.get("ts"):
            continue
        for lvl, color in (("95", "#38bdf8"), ("80", "#818cf8")):
            fig.add_trace(go.Scatter(x=d["ts"], y=[v * 100 for v in d[f"cobertura{lvl}"]], mode="lines",
                                     name=f"{label} · {lvl}%", line={"color": color, "dash": dash, "width": 1.8}))
    if not fig.data:
        return empty_figure("Sin pronósticos evaluables todavía.", revision)
    for lvl in (95, 80):
        fig.add_hline(y=lvl, line_dash="dash", line_color="#8b97b1", annotation_text=f"meta {lvl}%",
                      annotation_position="bottom right")
    fig.update_layout(**BASE, height=320, hovermode="x unified", uirevision=revision, margin={"t": 50},
                      title=f'Monitoreo · cobertura móvil ({mon.get("h", 1)} sesión/es, ventana 20)',
                      legend={"orientation": "h", "y": -0.25},
                      yaxis={"title": "Cobertura (%)", "range": [0, 105], "ticksuffix": "%"})
    return fig
