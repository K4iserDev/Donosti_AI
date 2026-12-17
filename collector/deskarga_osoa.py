# collector/backfill_bronze.py
import os
from io import StringIO
import pandas as pd
import requests
from pymongo import MongoClient, UpdateOne

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

URL = os.getenv("SMARTCITY_URL", "http://192.168.223.10")
MONGO_URI = os.getenv("MONGO_URI", "mongodb://192.168.223.11:27017")
DB_NAME = os.getenv("DB_NAME", "smartcity_donostia")
RAW_BACKUP_DIR = os.getenv("RAW_BACKUP_DIR", "data/bronze_raw")

BILDUMAK = {
    "hiria":        ("/api/city.csv",        ["timestamp"]),
    "trafikoa":     ("/api/traffic.csv",     ["timestamp", "sensor_id"]),
    "oinezkoak":  ("/api/pedestrians.csv", ["timestamp", "sensor_id"]),
    "autobusak":    ("/api/buses.csv",       ["timestamp", "line_id"]),
    "bizikletak":   ("/api/bikes.csv",       ["timestamp", "station_id"]),
    "aparkalekuak": ("/api/parking.csv",     ["timestamp", "parking_id"]),
    "eguraldia":    ("/api/weather.csv",     ["time"]),
    "ekitaldiak":   ("/api/events.csv",      ["id"]),
}


def descargar_en_bruto(guardar_disco: bool = True, tamano_lote: int = 5000):
    os.makedirs(RAW_BACKUP_DIR, exist_ok=True)
    client = MongoClient(MONGO_URI)
    db = client[DB_NAME]

    for izena, (bidea, gakoak) in BILDUMAK.items():
        try:
            resp = requests.get(f"{URL}{bidea}", timeout=60)
            resp.raise_for_status()
            if not resp.text.strip():
                print(f"- {izena}: sin datos en la API")
                continue

            if guardar_disco:
                ruta_csv = os.path.join(RAW_BACKUP_DIR, f"{izena}_full.csv")
                with open(ruta_csv, "w", encoding="utf-8") as f:
                    f.write(resp.text)

            df = pd.read_csv(StringIO(resp.text))
            if df.empty:
                print(f"- {izena}: DataFrame vacío")
                continue

            # Asegurar que existan todas las columnas clave antes de hacer upsert
            gako_baliozkoak = [g for g in gakoak if g in df.columns]
            if not gako_baliozkoak:
                print(f"- {izena}: no se encontraron claves {gakoak}, se omite para evitar duplicados")
                continue

            registros = df.where(pd.notnull(df), None).to_dict(orient="records")
            bilduma = db[izena]
            total_operaciones = 0

            for i in range(0, len(registros), tamano_lote):
                lote = registros[i : i + tamano_lote]
                operaciones = [
                    UpdateOne(
                        {k: doc.get(k) for k in gako_baliozkoak},
                        {"$set": doc},
                        upsert=True,
                    )
                    for doc in lote
                ]
                if operaciones:
                    bilduma.bulk_write(operaciones, ordered=False)
                    total_operaciones += len(operaciones)

            print(f"- {izena}: {total_operaciones:,} registros sincronizados en Bronze")
        except Exception as e:
            print(f"- {izena}: error -> {e}")

    client.close()


if __name__ == "__main__":
    descargar_en_bruto(guardar_disco=True)