# Per-unit axis style registry: extend here to support new units (%, MXN, EUR...).
UNIT_STYLES: dict[str, dict] = {
    "USD": {"title": "Precio (USD)", "color": "#38bdf8", "tickprefix": "$"},
    "%": {"title": "Porcentaje (%)", "color": "#fb7185", "ticksuffix": "%"},
    "MXN": {"title": "Pesos (MXN)", "color": "#34d399", "tickprefix": "MX$"},
    "EUR": {"title": "Euros (EUR)", "color": "#a78bfa", "tickprefix": "€"},
}
DEFAULT_STYLE = {"title": "Valor", "color": "#8b97b1"}
SERIES_PALETTE = [
    "#38bdf8", "#fbbf24", "#34d399", "#fb7185", "#a78bfa", "#f97316",
    "#f472b6", "#2dd4bf", "#a3e635", "#818cf8", "#e879f9",
]
AXIS_GAP = 0.06


# Style for a unit with fallback; used to color-code each vertical axis.
def style_for(unit: str) -> dict:
    return {**DEFAULT_STYLE, **UNIT_STYLES.get(unit, {"title": unit})}


# Assigns one y-axis index (1-based) per distinct unit, in order of appearance.
def assign_axes(units: list[str]) -> dict[str, int]:
    axes: dict[str, int] = {}
    for u in units:
        axes.setdefault(u, len(axes) + 1)
    return axes


# Builds plotly yaxis/yaxis2... layout entries: alternating left/right, color-coded by unit.
def build_axis_layout(axes: dict[str, int]) -> tuple[dict, list[float]]:
    n_right = len(axes) // 2
    n_left = len(axes) - n_right
    domain = [AXIS_GAP * max(n_left - 1, 0), 1 - AXIS_GAP * n_right]
    layout, left, right = {}, 0, 0
    for unit, idx in axes.items():
        st = style_for(unit)
        key = "yaxis" if idx == 1 else f"yaxis{idx}"
        axis = {
            "title": {"text": st["title"], "font": {"color": st["color"]}},
            "tickfont": {"color": st["color"]}, "linecolor": st["color"], "showline": True,
            "tickprefix": st.get("tickprefix", ""), "ticksuffix": st.get("ticksuffix", ""),
            "showgrid": idx == 1, "uirevision": "timeline",
        }
        if idx == 1:
            axis.update(side="left")
            left += 1
        else:
            axis.update(overlaying="y", anchor="free")
            if idx % 2 == 0:
                axis.update(side="right", position=min(domain[1] + AXIS_GAP * right, 1))
                right += 1
            else:
                axis.update(side="left", position=max(domain[0] - AXIS_GAP * left, 0))
                left += 1
        layout[key] = axis
    return layout, domain
