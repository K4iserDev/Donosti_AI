# etl/kalitatea.py
from datetime import datetime, timezone
import numpy as np
import pandas as pd

from etl.transform import RANGOS_BUSES, MAX_VELOCIDAD

# Reglas del resto de fuentes: claves y (mínimo, máximo) por columna.
# El máximo puede depender de otra columna de la misma fila.
REGLAS = {
    "autobusak": (["line_id", "timestamp"], {
        **RANGOS_BUSES,
        "passengers": (0, lambda d: d["capacity"]),
        "buses": (0, lambda d: d["fleet"]),
        "full_buses": (0, lambda d: d["fleet"]),
    }),
    "aparkalekuak": (["parking_id", "timestamp"], {
        "capacity": (1, np.inf),
        "occupied": (0, lambda d: d["capacity"] * 1.1),
        "free": (0, lambda d: d["capacity"]),
    }),
    "bizikletak": (["station_id", "timestamp"], {
        "capacity": (1, np.inf),
        "bikes": (0, lambda d: d["capacity"] * 1.1),
        "free_docks": (0, lambda d: d["capacity"]),
        "takes": (0, 500),
        "returns": (0, 500),
    }),
    "hiria": (["timestamp"], {
        "avg_speed_kmh": (0, MAX_VELOCIDAD),
        **{c: (0, np.inf) for c in ["cars", "stopped", "delay_min", "trips_done", "trips_lost", "buses",
                                    "bus_passengers", "bus_waiting", "bus_unserved", "parkings_full"]},
    }),
}


def auditar_calidad(df_raw: pd.DataFrame, dataset: str) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Audita buses, parkings, bicis o ciudad y devuelve (df_warnings, df_rejected, kpis)."""
    total = len(df_raw)
    if total == 0:
        return pd.DataFrame(), pd.DataFrame(), {}

    claves, rangos = REGLAS[dataset]
    df = df_raw.reset_index(drop=True)
    fecha = pd.to_datetime(df["timestamp"], format="mixed", errors="coerce")
    ids = [c for c in claves if c != "timestamp"]

    nulo = df[ids].isna().any(axis=1) | fecha.isna()
    duplicado = df[ids].assign(_f=fecha).duplicated()
    motivo = np.select([nulo, duplicado], ["NULL_O_FORMATO_INVALIDO", "DUPLICADO"], default="")
    rechazado = motivo != ""
    columnas = [c for c in [*claves, *rangos] if c in df.columns]
    df_rejected = df.loc[rechazado, columnas].assign(motivo_rechazo=motivo[rechazado])

    num = df.reindex(columns=list(rangos)).apply(pd.to_numeric, errors="coerce")
    fallos = pd.Series("", index=df.index)
    for col, (minimo, maximo) in rangos.items():
        tope = maximo(num) if callable(maximo) else maximo
        # Los huecos no son fallos de rango: se cuentan en completeness_pct
        malo = (num[col] < minimo) | (num[col] > tope)
        fallos = fallos.where(~malo, fallos + " " + col)
    aviso = (fallos != "") & ~rechazado
    df_warnings = df.loc[aviso, columnas].assign(motivo_warning="FUERA_DE_RANGO:" + fallos[aviso])

    presentes = [c for c in rangos if c in df.columns]
    n_rej, n_warn = int(rechazado.sum()), int(aviso.sum())
    kpis = {
        "dataset": dataset,
        "fecha_ejecucion": datetime.now(timezone.utc),
        "total_bruto": total,
        "validos": total - n_rej - n_warn,
        "warnings": n_warn,
        "rechazados": n_rej,
        "completeness_pct": round(float(num[presentes].notna().mean().mean()) * 100, 2) if presentes else 0.0,
        "uniqueness_pct": round((1 - duplicado.mean()) * 100, 2),
        "validity_pct": round((total - n_rej) / total * 100, 2),
        "error_rate_pct": round(n_rej / total * 100, 2),
        "ultimo_timestamp": fecha.max() if fecha.notna().any() else None,
    }
    return df_warnings, df_rejected, kpis


def _fuera_de_rango(df: pd.DataFrame, columnas: list[str], maximo: float) -> pd.Series:
    """True si alguna de las columnas (las que existan) es negativa o demasiado alta."""
    num = df.reindex(columns=columnas).apply(pd.to_numeric, errors="coerce")
    return ((num < 0) | (num > maximo)).any(axis=1)


def auditar_calidad_trafico(
    df_raw: pd.DataFrame,
    sensores_validos: set,
    max_count: float = 500.0,
    max_speed: float = 120.0,
) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Audita calidad de tráfico y devuelve (df_warnings, df_rejected, kpis)."""
    total_bruto = len(df_raw)
    if total_bruto == 0:
        return pd.DataFrame(), pd.DataFrame(), {}

    df = df_raw.copy()
    df["timestamp_dt"] = pd.to_datetime(df.get("timestamp"), format="mixed", errors="coerce")
    df["count_num"] = pd.to_numeric(df.get("count"), errors="coerce")
    df["speed_num"] = pd.to_numeric(df.get("avg_speed_kmh"), errors="coerce")

    # 1. REJECTED (NULL, FORMAT, INTEGRITY, DUPLICATE)
    cond_null_format = df["sensor_id"].isna() | df["timestamp_dt"].isna()
    cond_integrity = ~df["sensor_id"].isin(sensores_validos)
    cond_duplicate = df.duplicated(subset=["sensor_id", "timestamp_dt"], keep="first")

    motivo_rechazo = np.select(
        [cond_null_format, cond_integrity, cond_duplicate],
        ["NULL_O_FORMATO_INVALIDO", "INTEGRIDAD_SENSOR_INACTIVO", "DUPLICADO"],
        default="",
    )
    mask_rejected = motivo_rechazo != ""
    cols_rej = [c for c in ["sensor_id", "sensor_name", "timestamp", "count", "count_fwd", "count_bwd", "avg_speed_kmh"] if c in df.columns]
    df_rejected = df.loc[mask_rejected, cols_rej].copy()
    df_rejected["motivo_rechazo"] = motivo_rechazo[mask_rejected]

    # 2. WARNINGS sobre registros activos (RANGE & CONSISTENCY)
    df_activos = df.loc[~mask_rejected].copy()
    cond_range_count = (
        df_activos["count_num"].isna() | (df_activos["count_num"] < 0) | (df_activos["count_num"] > max_count)
    )
    cond_range_speed = (df_activos["speed_num"] < 0) | (df_activos["speed_num"] > max_speed)
    cond_consistency = (df_activos["count_num"] > 0) & (df_activos["speed_num"] == 0)

    motivo_warning = np.select(
        [cond_range_count, cond_range_speed, _fuera_de_rango(df_activos, ["count_fwd", "count_bwd"], max_count),
         cond_consistency],
        ["RANGO_COUNT_IMPUTADO", "RANGO_VELOCIDAD_ANOMALA", "RANGO_SENTIDO_CORREGIDO", "INCONSISTENCIA_VELOCIDAD_CERO"],
        default="",
    )
    mask_warning = motivo_warning != ""
    df_warnings = df_activos.loc[mask_warning, cols_rej].copy()
    df_warnings["motivo_warning"] = motivo_warning[mask_warning]

    # 3. KPIs de Data Quality
    n_valid = len(df_activos) - len(df_warnings)
    n_warn = len(df_warnings)
    n_rej = len(df_rejected)

    kpis = {
        "dataset": "trafikoa",
        "fecha_ejecucion": datetime.now(timezone.utc),
        "total_bruto": total_bruto,
        "validos": n_valid,
        "warnings": n_warn,
        "rechazados": n_rej,
        "completeness_pct": round((1 - cond_null_format.mean()) * 100, 2),
        "uniqueness_pct": round((1 - cond_duplicate.mean()) * 100, 2),
        "integrity_pct": round((1 - cond_integrity.mean()) * 100, 2),
        "validity_pct": round(((n_valid + n_warn) / total_bruto) * 100, 2),
        "error_rate_pct": round((n_rej / total_bruto) * 100, 2),
        "ultimo_timestamp": df_activos["timestamp_dt"].max() if not df_activos.empty else None,
    }
    return df_warnings, df_rejected, kpis


def auditar_calidad_peatones(
    df_raw: pd.DataFrame,
    sensores_validos: set,
    max_count: float = 1000.0,
) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Audita calidad de peatones y devuelve (df_warnings, df_rejected, kpis)."""
    total_bruto = len(df_raw)
    if total_bruto == 0:
        return pd.DataFrame(), pd.DataFrame(), {}

    df = df_raw.copy()
    df["timestamp_dt"] = pd.to_datetime(df.get("timestamp"), format="mixed", errors="coerce")
    df["count_num"] = pd.to_numeric(df.get("count"), errors="coerce")

    # 1. REJECTED
    cond_null_format = df["sensor_id"].isna() | df["timestamp_dt"].isna()
    cond_integrity = ~df["sensor_id"].isin(sensores_validos)
    cond_duplicate = df.duplicated(subset=["sensor_id", "timestamp_dt"], keep="first")

    motivo_rechazo = np.select(
        [cond_null_format, cond_integrity, cond_duplicate],
        ["NULL_O_FORMATO_INVALIDO", "INTEGRIDAD_SENSOR_INACTIVO", "DUPLICADO"],
        default="",
    )
    mask_rejected = motivo_rechazo != ""
    cols_rej = [c for c in ["sensor_id", "sensor_name", "timestamp", "count", "count_walk", "count_cross", "present"] if c in df.columns]
    df_rejected = df.loc[mask_rejected, cols_rej].copy()
    df_rejected["motivo_rechazo"] = motivo_rechazo[mask_rejected]

    # 2. WARNINGS (NaNs puntuales de P17/P20 o conteos fuera de rango)
    df_activos = df.loc[~mask_rejected].copy()
    cond_range_count = (
        df_activos["count_num"].isna() | (df_activos["count_num"] < 0) | (df_activos["count_num"] > max_count)
    )
    cond_detalle = _fuera_de_rango(df_activos, ["count_walk", "count_cross", "present"], max_count)
    mask_warning = cond_range_count | cond_detalle
    df_warnings = df_activos.loc[mask_warning, cols_rej].copy()
    df_warnings["motivo_warning"] = np.where(
        cond_range_count[mask_warning], "RANGO_O_NAN_IMPUTADO", "RANGO_DETALLE_CORREGIDO")

    # 3. KPIs de Data Quality
    n_valid = len(df_activos) - len(df_warnings)
    n_warn = len(df_warnings)
    n_rej = len(df_rejected)

    kpis = {
        "dataset": "oinezkoak",
        "fecha_ejecucion": datetime.now(timezone.utc),
        "total_bruto": total_bruto,
        "validos": n_valid,
        "warnings": n_warn,
        "rechazados": n_rej,
        "completeness_pct": round((1 - cond_null_format.mean()) * 100, 2),
        "uniqueness_pct": round((1 - cond_duplicate.mean()) * 100, 2),
        "integrity_pct": round((1 - cond_integrity.mean()) * 100, 2),
        "validity_pct": round(((n_valid + n_warn) / total_bruto) * 100, 2),
        "error_rate_pct": round((n_rej / total_bruto) * 100, 2),
        "ultimo_timestamp": df_activos["timestamp_dt"].max() if not df_activos.empty else None,
    }
    return df_warnings, df_rejected, kpis


if __name__ == "__main__":
    from etl.export import cargar_coleccion
    from etl.transform import kargatu_sentsore_katalogoa

    katalogoa = kargatu_sentsore_katalogoa()
    ids_t = {s["id"] for s in katalogoa.get("trafikoa", [])}
    ids_p = {s["id"] for s in katalogoa.get("oinezkoak", [])}

    for nombre, fn, ids in [
        ("TRAFIKOA", auditar_calidad_trafico, ids_t),
        ("OINEZKOAK", auditar_calidad_peatones, ids_p),
    ]:
        raw = cargar_coleccion(nombre.lower())
        df_w, df_r, kpis = fn(raw, ids)
        print(f"\n=== AUDITORÍA DE CALIDAD ({nombre}) ===")
        for k, v in kpis.items():
            if k not in ("dataset", "fecha_ejecucion"):
                print(f"  • {k:<18}: {v}")
        print(f"  • Desglose rechazos : {df_r['motivo_rechazo'].value_counts().to_dict()}")
        print(f"  • Desglose warnings : {df_w['motivo_warning'].value_counts().to_dict()}")
    print()