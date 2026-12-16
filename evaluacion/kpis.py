import pandas as pd


def calcular_kpis_baseline(df_hiria: pd.DataFrame, df_trafico: pd.DataFrame, df_peatones: pd.DataFrame) -> dict:
    """Calcula las métricas base de la ciudad sin intervención y el Score global (0 a 100)."""
    # 1. KPI Tráfico (35%): mayor velocidad y menor retraso -> mejor puntuación
    vel_media = df_hiria["avg_speed_kmh"].mean()
    retraso_medio = df_hiria["delay_min"].mean()
    score_trafico = max(0.0, min(100.0, (vel_media / 30.0) * 70.0 + max(0.0, 30.0 - retraso_medio * 5.0)))

    # 2. KPI Buses (25%): penaliza viajeros esperando y viajeros que no caben (unserved)
    espera_bus_media = df_hiria["bus_waiting"].mean()
    sin_servicio_bus = df_hiria["bus_unserved"].mean()
    score_bus = max(0.0, min(100.0, 100.0 - (espera_bus_media / 50.0) - (sin_servicio_bus * 0.5)))

    # 3. KPI Peatones y Bicis (20%): penaliza espera peatonal (ped_wait_s) y estaciones vacías/llenas
    espera_peaton_s = df_hiria["ped_wait_s"].mean()
    estaciones_mal = (df_hiria["stations_empty"] + df_hiria["stations_full"]).mean()
    score_peatones = max(0.0, min(100.0, 100.0 - (espera_peaton_s * 3.0) - (estaciones_mal * 2.0)))

    # 4. Costes de intervención (20%): en baseline no hay cambios -> 100 puntos
    score_costes = 100.0

    score_total = (
        0.35 * score_trafico
        + 0.25 * score_bus
        + 0.20 * score_peatones
        + 0.20 * score_costes
    )

    # Top 5 sensores de tráfico más congestionados para enfocar el Manager
    top_atascos = (
        df_trafico.groupby(["sensor_id", "sensor_name"])["indice_congestion"]
        .mean()
        .sort_values(ascending=False)
        .head(5)
        .reset_index()
        .to_dict(orient="records")
    )

    # Top 5 puntos peatonales con más cruce/espera
    top_peatones = (
        df_peatones.groupby(["sensor_id", "sensor_name"])["count"]
        .mean()
        .sort_values(ascending=False)
        .head(5)
        .reset_index()
        .to_dict(orient="records")
    )

    return {
        "score_total": round(score_total, 2),
        "desglose": {
            "trafico_35": round(score_trafico, 2),
            "bus_25": round(score_bus, 2),
            "peatones_bicis_20": round(score_peatones, 2),
            "costes_20": round(score_costes, 2),
        },
        "metricas_crudas": {
            "velocidad_media_kmh": round(vel_media, 2),
            "retraso_medio_min": round(retraso_medio, 2),
            "bus_esperando_media": round(espera_bus_media, 1),
            "bus_sin_servicio_media": round(sin_servicio_bus, 1),
            "espera_peaton_seg": round(espera_peaton_s, 2),
        },
        "top_5_sensores_trafico": top_atascos,
        "top_5_sensores_peatones": top_peatones,
    }