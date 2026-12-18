# Compara el tráfico de la API del simulador con el de MongoDB
import io
import os
import urllib.request

import pandas as pd
from pymongo import MongoClient

API = os.getenv("SMARTCITY_URL", "http://192.168.223.10") + "/api/traffic.csv"
MONGO = os.getenv("MONGO_URI", "mongodb://mongodb:27017/")


def preparar(df):
    df = df.copy()
    df["ts"] = pd.to_datetime(df["timestamp"], format="mixed", errors="coerce")
    df["dia"] = df["ts"].dt.strftime("%Y-%m-%d")
    return df[["ts", "dia", "sensor_id"]]


def comparar(api, mongo):
    a, m = preparar(api), preparar(mongo)
    print(f"Filas API: {len(a):,}   Filas MongoDB: {len(m):,}")
    print(f"Fechas API:     {a.ts.min()} -> {a.ts.max()}")
    print(f"Fechas MongoDB: {m.ts.min()} -> {m.ts.max()}")
    print(f"Sensores API: {a.sensor_id.nunique()}   Sensores MongoDB: {m.sensor_id.nunique()}")
    solo_m = sorted(set(m.sensor_id) - set(a.sensor_id))
    solo_a = sorted(set(a.sensor_id) - set(m.sensor_id))
    print("Sensores solo en MongoDB:", solo_m[:15], "...(%d)" % len(solo_m) if len(solo_m) > 15 else "")
    print("Sensores solo en la API:", solo_a[:15])
    print(f"Duplicados reales en MongoDB (misma fecha y sensor): {m.duplicated(['ts', 'sensor_id']).sum():,}")
    print(f"Duplicados en la API: {a.duplicated(['ts', 'sensor_id']).sum():,}")

    clave = m.merge(a[["ts", "sensor_id"]].drop_duplicates(), on=["ts", "sensor_id"], how="left", indicator=True)
    extra = clave[clave["_merge"] == "left_only"]
    print(f"\nFilas de MongoDB que NO están en la API: {len(extra):,}")
    if len(extra):
        print("  Por sensor (las 5 mayores):")
        print(extra.sensor_id.value_counts().head(5).to_string())
        print("  Por día (las 5 mayores):")
        print(extra.dia.value_counts().head(5).to_string())
    falta = a.drop_duplicates(["ts", "sensor_id"]).merge(
        m[["ts", "sensor_id"]].drop_duplicates(), on=["ts", "sensor_id"], how="left", indicator=True)
    print(f"Filas de la API que faltan en MongoDB: {(falta['_merge'] == 'left_only').sum():,}")


if __name__ == "__main__":
    print("Descargando la API (puede tardar)...")
    with urllib.request.urlopen(API, timeout=300) as r:
        api = pd.read_csv(io.BytesIO(r.read()))
    with MongoClient(MONGO) as c:
        mongo = pd.DataFrame(list(c["smartcity_donostia"]["trafikoa"].find({}, {"_id": 0, "timestamp": 1, "sensor_id": 1})))
    comparar(api, mongo)