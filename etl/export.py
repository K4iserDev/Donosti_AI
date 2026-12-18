# etl/extract.py
"""Lectura de las colecciones Bronze de MongoDB."""
import pandas as pd
from etl.mongo import db


# Columnas que se quedan como texto aunque parezcan números
_TEXTO = {"id", "timestamp", "time", "condition", "zona"}


def _numericas_automaticas(df: pd.DataFrame) -> pd.DataFrame:
    """Convierte en número las columnas que lo son, aunque algún valor llegue como texto."""
    for col in df.columns:
        serie = df[col]
        if col in _TEXTO or col.endswith(("_id", "_name")):
            continue
        if not (pd.api.types.is_object_dtype(serie) or pd.api.types.is_string_dtype(serie)):
            continue
        convertido = pd.to_numeric(serie, errors="coerce")
        con_valor = serie.notna()
        if con_valor.any() and convertido[con_valor].notna().mean() >= 0.9:
            df[col] = convertido
    return df


def cargar_coleccion(nombre_coleccion: str, desde_timestamp=None, hasta_timestamp=None) -> pd.DataFrame:
    """Devuelve la colección entera, o solo el tramo de fechas indicado."""
    filtro = {}
    # En Bronze la fecha está guardada como texto ISO (2026-01-07T10:30:00)
    if desde_timestamp is not None:
        filtro["timestamp"] = {"$gte": desde_timestamp.strftime("%Y-%m-%dT%H:%M:%S")}
    if hasta_timestamp is not None:
        filtro.setdefault("timestamp", {})["$lt"] = hasta_timestamp.strftime("%Y-%m-%dT%H:%M:%S")
    cursor = db[nombre_coleccion].find(filtro, {"_id": 0})
    return _numericas_automaticas(pd.DataFrame(list(cursor)))
