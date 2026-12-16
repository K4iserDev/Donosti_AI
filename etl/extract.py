# etl/extract.py
import os
import pandas as pd
from pymongo import MongoClient

MONGO_URI = os.getenv("MONGO_URI", "mongodb://192.168.223.11:27017")
DB_NAME = os.getenv("DB_NAME", "smartcity_donostia")


def cargar_coleccion(nombre_coleccion: str, filtro: dict = None) -> pd.DataFrame:
    client = MongoClient(MONGO_URI)
    db = client[DB_NAME]
    cursor = db[nombre_coleccion].find(filtro or {}, {"_id": 0})
    return pd.DataFrame(list(cursor))


if __name__ == "__main__":
    print(cargar_coleccion("trafikoa").head())