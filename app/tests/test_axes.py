from app.axes import assign_axes, build_axis_layout
from app.callbacks import year_window
from app.figures import timeline_figure


# One axis per distinct unit, numbered by first appearance.
def test_assign_axes():
    assert assign_axes(["USD", "USD", "%", "MXN"]) == {"USD": 1, "%": 2, "MXN": 3}


# Axis layout color-codes each unit axis and keys follow plotly naming.
def test_axis_layout():
    layout, domain = build_axis_layout({"USD": 1, "%": 2, "MXN": 3})
    assert set(layout) == {"yaxis", "yaxis2", "yaxis3"}
    assert layout["yaxis2"]["tickfont"]["color"] != layout["yaxis"]["tickfont"]["color"]
    assert domain[0] < domain[1]


# Reversed years are swapped into a full-year ISO window.
def test_year_window():
    assert year_window(2024, 2020) == ("2020-01-01", "2024-12-31")


# Two units produce two y-axes in the figure.
def test_timeline_two_units():
    s = [{"symbol": "A", "unit": "USD", "ts": ["2020-01-01"], "values": [1.0]},
         {"symbol": "B", "unit": "%", "ts": ["2020-01-01"], "values": [2.0]}]
    fig = timeline_figure(s)
    assert "yaxis2" in fig.layout and fig.data[1].yaxis == "y2"


# Zoom ranges from relayoutData are re-applied; autorange resets them.
def test_apply_relayout():
    from app.figures import apply_relayout
    fig = timeline_figure([{"symbol": "A", "unit": "USD", "ts": ["2020-01-01", "2020-02-01"], "values": [1, 2]}])
    assert fig.layout.xaxis.uirevision == "timeline" and fig.layout.yaxis.uirevision == "timeline"
    apply_relayout(fig, {"xaxis.range[0]": "2020-01-05", "xaxis.range[1]": "2020-01-20", "yaxis.range": [1, 2]})
    assert tuple(fig.layout.xaxis.range) == ("2020-01-05", "2020-01-20")
    assert tuple(fig.layout.yaxis.range) == (1, 2)
    fig2 = timeline_figure([{"symbol": "A", "unit": "USD", "ts": ["2020-01-01"], "values": [1]}])
    apply_relayout(fig2, {"xaxis.range[0]": "a", "xaxis.range[1]": "b", "xaxis.autorange": True})
    assert fig2.layout.xaxis.range is None
