import os
import yaml
import pandas as pd
from pymongo import MongoClient
from sentsoreak.sentsoren_ubikazioa import estimar_zona

MONGO_URI = os.getenv("MONGO_URI", "mongodb://192.168.223.11:27017")
DB_NAME = os.getenv("DB_NAME", "smartcity_donostia")
OUTPUT_PATH = os.getenv("OUTPUT_PATH", "config/sensores_activos.yaml")


def extraer_catalogo(db, coleccion: str) -> list[dict]:
    ultimo = db[coleccion].find_one(sort=[("timestamp", -1)])
    if not ultimo:
        return []

    ultimo_ts = ultimo["timestamp"]
    activos = db[coleccion].distinct("sensor_id", {"timestamp": ultimo_ts})

    pipeline = [
        {"$match": {"sensor_id": {"$in": activos}}},
        {"$sort": {"timestamp": 1}},
        {
            "$group": {
                "_id": "$sensor_id",
                "nombre": {"$last": "$sensor_name"},
                "x": {"$last": "$x"},
                "z": {"$last": "$z"},
            }
        },
    ]
    datos = list(db[coleccion].aggregate(pipeline))
    df = pd.DataFrame(datos).rename(columns={"_id": "id"})
    df["num"] = df["id"].str.extract(r"(\d+)").astype(float)
    df = df.sort_values("num")

    catalogo = []
    for _, r in df.iterrows():
        x_val = float(r["x"]) if pd.notna(r["x"]) else None
        z_val = float(r["z"]) if pd.notna(r["z"]) else None
        catalogo.append({
            "id": r["id"],
            "nombre": str(r["nombre"]).strip(),
            "barrio": estimar_zona(x_val, z_val),
            "x": round(x_val, 2) if x_val is not None else None,
            "z": round(z_val, 2) if z_val is not None else None,
        })
    return catalogo


def main():
    client = MongoClient(MONGO_URI)
    db = client[DB_NAME]

    trafico = extraer_catalogo(db, "trafikoa")
    peatones = extraer_catalogo(db, "oinezkoak")

    payload = {
        "total_sensores": len(trafico) + len(peatones),
        "trafikoa": trafico,
        "oinezkoak": peatones,
    }

    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        yaml.safe_dump(payload, f, allow_unicode=True, sort_keys=False)

    print(f"Katalogoa gordeta: {OUTPUT_PATH} ({len(trafico)} trafiko + {len(peatones)} oinezko)")


if __name__ == "__main__":
    main()