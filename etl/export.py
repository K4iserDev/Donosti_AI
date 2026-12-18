# etl/extract.py
"""Lectura de las colecciones Bronze de MongoDB."""
import os

import pandas as pd
from pymongo import MongoClient

MONGO_URI = os.getenv("MONGO_URI", "mongodb://192.168.223.11:27017")
DB_NAME = os.getenv("DB_NAME", "smartcity_donostia")


def cargar_coleccion(nombre_coleccion: str, desde_timestamp=None, hasta_timestamp=None) -> pd.DataFrame:
    """Devuelve la colección entera, o solo el tramo de fechas indicado."""
    filtro = {}
    # En Bronze la fecha está guardada como texto ISO (2026-01-07T10:30:00)
    if desde_timestamp is not None:
        filtro["timestamp"] = {"$gte": desde_timestamp.strftime("%Y-%m-%dT%H:%M:%S")}
    if hasta_timestamp is not None:
        filtro.setdefault("timestamp", {})["$lt"] = hasta_timestamp.strftime("%Y-%m-%dT%H:%M:%S")
    with MongoClient(MONGO_URI) as client:
        cursor = client[DB_NAME][nombre_coleccion].find(filtro, {"_id": 0})
        return pd.DataFrame(list(cursor))
