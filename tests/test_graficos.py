import pandas as pd

from dashboard.graficos import numero, preparar_senal


def test_preparar_senal_clasifica_cada_punto():
    ts = ["2026-03-01T10:00:00", "2026-03-01T10:05:00", "2026-03-01T10:10:00"]
    crudo = pd.DataFrame({"timestamp": ts, "v": ["40", "7111.2", ""]})
    limpio = pd.DataFrame({"timestamp": pd.to_datetime(ts), "v": [40.0, 40, 40]})
    assert preparar_senal(crudo, limpio, "v")["estado"].tolist() == ["igual", "imposible", "hueco"]


def test_numero_en_formato_espanol():
    assert numero(1234567.5, 1) == "1.234.567,5"
    assert numero(float("nan")) == "—"
