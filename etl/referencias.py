# etl/referencias.py
"""Calcula los valores normales de cada sensor de tráfico y los deja fijos.

Solo usa datos anteriores a la fecha de corte, la misma que separa entrenamiento y prueba.
Uso, desde la raíz del proyecto: python -m etl.referencias 2026-05-15
Después hay que reconstruir el ETL y ejecutar etl.reprocesar.
"""
import sys
from pathlib import Path

import pandas as pd
import yaml

from etl.transform import ERREFERENTZIA_BIDEA

CORTE = "2026-05-15"


def calcular(df: pd.DataFrame, corte: str = CORTE) -> dict:
    df = df[df["timestamp"] < pd.Timestamp(corte)]
    g = df.groupby("sensor_id")
    tabla = pd.DataFrame({
        "vel_libre": g["avg_speed_kmh"].quantile(0.90),
        "vel_mediana": g["avg_speed_kmh"].median(),
        "p75_count": g["count"].quantile(0.75),
    }).round(2)
    return {"datos_hasta": corte, "sensores": tabla.to_dict(orient="index")}


if __name__ == "__main__":
    corte = sys.argv[1] if len(sys.argv) > 1 else CORTE
    ruta = Path(__file__).resolve().parent.parent / "data" / "processed" / "trafikoa.parquet"
    refs = calcular(pd.read_parquet(ruta, columns=["sensor_id", "timestamp", "avg_speed_kmh", "count"]), corte)
    with open(ERREFERENTZIA_BIDEA, "w", encoding="utf-8") as f:
        yaml.safe_dump(refs, f, sort_keys=False)
    print(f"{len(refs['sensores'])} sensores guardados en {ERREFERENTZIA_BIDEA}")
