import pandas as pd

from etl.kalitatea import auditar_calidad

TS = pd.date_range("2026-03-01", periods=3, freq="5min").astype(str)


def test_buses_detecta_valores_imposibles():
    avisos, rechazos, kpis = auditar_calidad(pd.DataFrame({
        "timestamp": TS, "line_id": "L1", "capacity": 240, "fleet": 7,
        "passengers": [40, -258, 21394], "waiting": [5, 5, 8160],
    }), "autobusak")
    assert avisos["motivo_warning"].tolist() == ["FUERA_DE_RANGO: passengers", "FUERA_DE_RANGO: waiting passengers"]
    assert rechazos.empty
    assert kpis["validos"] == 1


def test_bicis_detecta_duplicados_y_huecos():
    avisos, rechazos, kpis = auditar_calidad(pd.DataFrame({
        "timestamp": [TS[0], TS[0], TS[1]], "station_id": "B1", "capacity": 20, "bikes": [5, 5, None],
    }), "bizikletak")
    assert avisos.empty
    assert rechazos["motivo_rechazo"].tolist() == ["DUPLICADO"]
    assert kpis["completeness_pct"] < 100
