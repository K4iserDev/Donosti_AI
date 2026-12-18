import pandas as pd

from dashboard.capas import comparar

TS = ["2026-03-01T10:00:00", "2026-03-01T10:05:00", "2026-03-01T10:10:00"]


def test_comparar_distingue_corregido_relleno_y_sin_cambios():
    crudo = pd.DataFrame({"timestamp": TS, "sensor_id": "S34", "count": ["5", "6", "7"],
                          "avg_speed_kmh": ["40", "7111.2", ""]})
    limpio = pd.DataFrame({"timestamp": pd.to_datetime(TS), "sensor_id": "S34", "count": [5.0, 6, 7],
                           "avg_speed_kmh": [40.0, 40, 40]})
    r = comparar(crudo, limpio, "trafikoa")
    assert r["cambio"].tolist() == ["relleno", "corregido"]
    assert set(r["columna"]) == {"avg_speed_kmh"}
    assert r["api"].tolist()[1] == 7111.2 and r["limpio"].tolist() == [40, 40]
