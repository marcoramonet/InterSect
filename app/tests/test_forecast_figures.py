from app.callbacks import model_card
from app.figures import forecast_fan, monitoring_figure

FC = {
    "symbol": "IBM", "version": "v1", "unidad": "USD nominales", "ts_origen": "2026-11-30",
    "precio_base": 100.0, "pce_extrapolado": True,
    "historia": {"ts": ["2026-11-27", "2026-11-30"], "values": [99.0, 100.0]},
    "puntos": [{"h": h, "ts_objetivo": f"2026-12-0{h}", "centro": 100.0, "lo80": 100 - h, "hi80": 100 + h,
                "lo95": 100 - 2 * h, "hi95": 100 + 2 * h} for h in (1, 2)],
}


# El cono parte del último precio y trae historia, dos bandas (borde superior + relleno) y centro.
def test_forecast_fan():
    fig = forecast_fan(FC)
    assert len(fig.data) == 1 + 2 * 2 + 1
    assert fig.data[-1].x[0] == "2026-11-30" and fig.data[-1].y[0] == 100.0
    assert list(fig.data[2].y) == [100.0, 98.0, 96.0]  # lo95


def test_monitoring_figure_vacio_y_con_datos():
    assert not monitoring_figure({"offline": {"ts": []}, "online": {"ts": []}}).data
    mon = {"h": 1, "offline": {"ts": ["2026-06-01"], "cobertura80": [0.8], "cobertura95": [0.95]}, "online": {}}
    fig = monitoring_figure(mon)
    assert len(fig.data) == 2 and fig.data[0].y[0] == 95.0


def test_model_card():
    model = {"version": "v1", "metadata": {
        "campeones": {"centro": "RW", "volatilidad": "GARCH"}, "inicio_holdout": "2026-06-01",
        "compuertas": {"cobertura_95": {"ok": True, "detalle": ""}}},
        "metricas": {"holdout": {"promedio_h": {
            "centro": {"RW": {"theil_u": 1.0, "direccion": 0.51}},
            "volatilidad": {"GARCH": {"qlike_vs_vol21": -0.05}}}},
            "cobertura_holdout": {"h1": {"80": {"cobertura": 0.8}, "95": {"cobertura": 0.94}}}}}
    card = model_card(model, FC)
    assert "Modelo v1" in str(card) and "PCE extrapolado" in str(card)
