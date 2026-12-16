import os
import pandas as pd
from pymongo import MongoClient

MONGO_URI = os.getenv("MONGO_URI", "mongodb://192.168.223.11:27017")
DB_NAME = os.getenv("DB_NAME", "smartcity_donostia")


def auditar(db, coleccion: str, titulo: str):
    ultimo = db[coleccion].find_one(sort=[("timestamp", -1)])
    if not ultimo:
        return

    activos = db[coleccion].distinct("sensor_id", {"timestamp": ultimo["timestamp"]})
    docs = list(
        db[coleccion].find(
            {"sensor_id": {"$in": activos}},
            {"_id": 0, "sensor_id": 1, "sensor_name": 1, "count": 1, "x": 1, "z": 1},
        )
    )
    df = pd.DataFrame(docs)

    lineas_fallo = []
    for sid, g in df.groupby("sensor_id"):
        nombre = str(g["sensor_name"].iloc[-1])
        x, z = g["x"].iloc[-1], g["z"].iloc[-1]
        coords = f"({int(x)}, {int(z)})" if pd.notna(x) else "(-, -)"
        pct_ceros = (g["count"] == 0).mean() * 100
        media = g["count"].mean()
        fallos = []

        if pct_ceros > 85:
            fallos.append(f"Hilda (%{pct_ceros:.0f} zero, batazb: {media:.1f})")
        if g["count"].isna().any():
            fallos.append(f"NaN ({int(g['count'].isna().sum())} erreg.)")
        if (g["count"] > 300).any():
            fallos.append(f"Outlier (max={int(g['count'].max())})")
        if any(p in nombre.lower() for p in ["sentsorea", "prueba", "fuera"]):
            fallos.append("Izenik gabe")

        if fallos:
            lineas_fallo.append(f"  {sid:<5} {nombre[:26]:<26} {coords:<14} -> {', '.join(fallos)}")

    sanos = len(activos) - len(lineas_fallo)
    print(f"\n=== {titulo} | {sanos}/{len(activos)} ONDO | Azken datua: {ultimo['timestamp']} ===")
    if lineas_fallo:
        for linea in lineas_fallo:
            print(linea)
    else:
        print("  Dena ondo! Ez dago akatsik.")


def main():
    db = MongoClient(MONGO_URI)[DB_NAME]
    auditar(db, "trafikoa", "TRAFIKOA")
    auditar(db, "oinezkoak", "OINEZKOAK")
    print()


if __name__ == "__main__":
    main()