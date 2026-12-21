"""Ejecutar desde la raíz del proyecto: python -m pytest tests"""
import pandas as pd

from etl.transform import (
    limpiar_buses, limpiar_hiria, limpiar_parkings, limpiar_peatones, limpiar_trafico,
)

TS = pd.date_range("2026-03-01", periods=4, freq="5min").astype(str)


def test_trafico_quita_velocidades_imposibles():
    df = limpiar_trafico(pd.DataFrame({
        "timestamp": TS, "sensor_id": "S34", "sensor_name": "x", "count": 10,
        "avg_speed_kmh": [40, -45.2, 7111.2, 38],
    }))
    assert df["avg_speed_kmh"].tolist() == [40, 40, 40, 38]
    assert (df["indice_congestion"] >= 0).all()


def test_trafico_recupera_el_conteo_con_los_dos_sentidos():
    df = limpiar_trafico(pd.DataFrame({
        "timestamp": TS, "sensor_id": "S34", "sensor_name": "x", "avg_speed_kmh": 40,
        "count": [10, 7108, 10, 10], "count_fwd": [6, 20, 8278, 6], "count_bwd": [4, 5, 4, -3],
    }))
    assert df["count"].tolist() == [10, 25, 10, 10]
    assert df["count_fwd"].tolist() == [6, 20, 6, 6]
    assert df["count_bwd"].tolist() == [4, 5, 4, 4]


def test_peatones_recupera_cruces():
    df = limpiar_peatones(pd.DataFrame({
        "timestamp": TS, "sensor_id": "P10", "sensor_name": "x", "present": [1, -18, 9435, 2],
        "count": 30, "count_walk": [20, 9371, 20, 20], "count_cross": [10, 10, -47, 10],
    }))
    assert df["count_walk"].tolist() == [20] * 4
    assert df["count_cross"].tolist() == [10] * 4
    assert df["present"].dropna().between(0, 1000).all()


def test_buses_quita_pasajeros_imposibles():
    df = limpiar_buses(pd.DataFrame({
        "timestamp": TS, "line_id": "L1", "capacity": 240, "fleet": 7, "buses": [3, -3, 3, 3],
        "passengers": [40, -258, 21394, 60], "waiting": [50, 8160, 55, -119],
        "unserved": [0, 9262, -19, 0], "full_buses": [0, 7924, -29, 0],
    }))
    assert df["passengers"].tolist() == [40, 40, 40, 60]
    assert df["waiting"].tolist() == [50, 50, 55, 55]
    assert df["unserved"].tolist() == [0] * 4
    assert df["buses"].tolist() == [3] * 4


def test_sin_dato_de_lluvia_queda_vacio():
    hiria = pd.DataFrame({"timestamp": ["2026-01-05T07:00:00", "2026-04-07T09:00:00", "2026-04-07T12:00:00"],
                          "trips_lost": [3, -7, 4]})
    clima = pd.DataFrame({"time": ["2026-04-07T09:00:00", "2026-04-07T12:00:00"], "rain_mm_h": ["1.5", "0"],
                          "temperature_c": ["12", "13"], "condition": "x"})
    df = limpiar_hiria(hiria, clima)
    assert pd.isna(df["llueve"][0])
    assert df["llueve"].tolist()[1:] == [1, 0]
    assert df["trips_lost"].tolist() == [3, 3, 4]


def test_parking_con_fallo_no_parece_lleno():
    df = limpiar_parkings(pd.DataFrame({
        "timestamp": TS, "parking_id": "U-76_534", "capacity": [100, 100, 9000, 100],
        "occupied": [50, 7000, 50, 50], "free": [50, 50, 50, 50],
    }))
    assert df["occupancy_pct"].tolist() == [50] * 4
    assert df["lleno"].sum() == 0


def test_referencias_fijas_no_dependen_de_los_datos_nuevos():
    base = pd.DataFrame({
        "timestamp": TS, "sensor_id": "S34", "sensor_name": "x", "count": 10, "avg_speed_kmh": [40.0, 20, 30, 35],
    })
    futuro = base.assign(timestamp=pd.date_range("2026-03-02", periods=4, freq="5min").astype(str),
                         count=200, avg_speed_kmh=5.0)
    columnas = ["vel_libre_sensor", "p75_count_sensor", "es_cuello_botella"]
    solo = limpiar_trafico(base)[columnas]
    con_futuro = limpiar_trafico(pd.concat([base, futuro]))[columnas].head(4)
    pd.testing.assert_frame_equal(solo, con_futuro)


def test_hueco_tras_intervalo_sin_coches_copia_la_ultima_velocidad_medida():
    df = limpiar_trafico(pd.DataFrame({
        "timestamp": TS, "sensor_id": "S34", "sensor_name": "x",
        "count": [10, 0, 10, 10], "avg_speed_kmh": [20, None, 9999, None],
    }))
    assert df["origen_velocidad"].tolist() == ["medida", "sin_coches", "rellenada", "rellenada"]
    assert df["avg_speed_kmh"].tolist()[2:] == [20, 20]
    assert df["avg_speed_kmh"][1] > 20