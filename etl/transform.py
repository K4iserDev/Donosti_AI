import numpy as np
import pandas as pd


def _añadir_tiempo(df: pd.DataFrame, col_tiempo: str = "timestamp") -> pd.DataFrame:
    df = df.copy()
    df[col_tiempo] = pd.to_datetime(df[col_tiempo])
    df["hora"] = df[col_tiempo].dt.hour
    df["dia_semana"] = df[col_tiempo].dt.dayofweek
    df["es_finde"] = df["dia_semana"].isin([5, 6]).astype(int)
    return df


def limpiar_trafico(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    df = _añadir_tiempo(df)
    df = df.sort_values(["sensor_id", "timestamp"]).drop_duplicates(subset=["sensor_id", "timestamp"])

    # Unificar al último nombre asignado a cada sensor_id (ej. S1 -> Av de la Libertad)
    nombres = df.groupby("sensor_id")["sensor_name"].last()
    df["sensor_name"] = df["sensor_id"].map(nombres)

    # Si count == 0 y avg_speed_kmh es NaN, la vía está libre (no atascada)
    vel_libre = df.groupby("sensor_id")["avg_speed_kmh"].transform(lambda s: s.quantile(0.90)).fillna(30.0)
    df["avg_speed_kmh"] = np.where(
        (df["count"] == 0) & (df["avg_speed_kmh"].isna()),
        vel_libre,
        df["avg_speed_kmh"],
    )
    df["avg_speed_kmh"] = df["avg_speed_kmh"].fillna(df.groupby("sensor_id")["avg_speed_kmh"].transform("median"))

    # Ratio de congestión (vehículos / velocidad)
    df["indice_congestion"] = df["count"] / (df["avg_speed_kmh"] + 1.0)
    return df


def limpiar_peatones(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    df = _añadir_tiempo(df)
    df = df.sort_values(["sensor_id", "timestamp"]).drop_duplicates(subset=["sensor_id", "timestamp"])
    nombres = df.groupby("sensor_id")["sensor_name"].last()
    df["sensor_name"] = df["sensor_id"].map(nombres)
    return df


def limpiar_buses(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    df = _añadir_tiempo(df)
    df = df.sort_values(["line_id", "timestamp"]).drop_duplicates(subset=["line_id", "timestamp"])
    # Penalización por viajeros dejados en parada sin poder subir
    df["ratio_desatendidos"] = df["unserved"] / (df["passengers"] + df["waiting"] + 1.0)
    return df


def limpiar_hiria(df_hiria: pd.DataFrame, df_clima: pd.DataFrame = None) -> pd.DataFrame:
    if df_hiria.empty:
        return df_hiria
    df = _añadir_tiempo(df_hiria)
    df = df.sort_values("timestamp").drop_duplicates(subset=["timestamp"])

    if df_clima is not None and not df_clima.empty:
        clima = df_clima.copy()
        clima["time"] = pd.to_datetime(clima["time"])
        clima = clima.sort_values("time").drop_duplicates(subset=["time"])
        df = pd.merge_asof(
            df,
            clima[["time", "rain_mm_h", "temperature_c", "condition"]],
            left_on="timestamp",
            right_on="time",
            direction="nearest",
            tolerance=pd.Timedelta("1h"),
        )
        df["llueve"] = (df["rain_mm_h"].fillna(0) > 0.1).astype(int)
    return df