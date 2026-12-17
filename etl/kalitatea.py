# etl/kalitatea.py
from datetime import datetime, timezone
import numpy as np
import pandas as pd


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
    df["timestamp_dt"] = pd.to_datetime(df.get("timestamp"), errors="coerce")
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
    cols_rej = [c for c in ["sensor_id", "sensor_name", "timestamp", "count", "avg_speed_kmh"] if c in df.columns]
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
        [cond_range_count, cond_range_speed, cond_consistency],
        ["RANGO_COUNT_IMPUTADO", "RANGO_VELOCIDAD_ANOMALA", "INCONSISTENCIA_VELOCIDAD_CERO"],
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
    df["timestamp_dt"] = pd.to_datetime(df.get("timestamp"), errors="coerce")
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
    cols_rej = [c for c in ["sensor_id", "sensor_name", "timestamp", "count"] if c in df.columns]
    df_rejected = df.loc[mask_rejected, cols_rej].copy()
    df_rejected["motivo_rechazo"] = motivo_rechazo[mask_rejected]

    # 2. WARNINGS (NaNs puntuales de P17/P20 o conteos fuera de rango)
    df_activos = df.loc[~mask_rejected].copy()
    cond_range_count = (
        df_activos["count_num"].isna() | (df_activos["count_num"] < 0) | (df_activos["count_num"] > max_count)
    )
    mask_warning = cond_range_count
    df_warnings = df_activos.loc[mask_warning, cols_rej].copy()
    df_warnings["motivo_warning"] = "RANGO_O_NAN_IMPUTADO"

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
    from etl.extract import cargar_coleccion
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