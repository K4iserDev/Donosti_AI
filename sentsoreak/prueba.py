import os
import pandas as pd
from pymongo import MongoClient

MONGO_URI = os.getenv("MONGO_URI", "mongodb://192.168.223.11:27017")
DB_NAME = os.getenv("DB_NAME", "smartcity_donostia")

# Ajusta aquí el reparto si la limitación es 40 tráfico + 20 peatones (total 60)
MAX_TRAFICO = 40
MAX_PEATONES = 20


def evaluar_sensores(db, coleccion: str, limite: int) -> pd.DataFrame:
    pipeline = [
        {"$sort": {"timestamp": 1}},
        {
            "$group": {
                "_id": "$sensor_id",
                "nombre": {"$last": "$sensor_name"},
                "x": {"$last": "$x"},
                "z": {"$last": "$z"},
                "media": {"$avg": "$count"},
                "std": {"$stdDevPop": "$count"},
                "maximo": {"$max": "$count"},
                "total_docs": {"$sum": 1},
                "ceros": {"$sum": {"$cond": [{"$eq": ["$count", 0]}, 1, 0]}},
            }
        },
    ]
    datos = list(db[coleccion].aggregate(pipeline))
    if not datos:
        return pd.DataFrame()

    df = pd.DataFrame(datos).rename(columns={"_id": "id"})
    df["pct_ceros"] = (df["ceros"] / df["total_docs"]) * 100

    # Puntuación de utilidad: premia actividad + variabilidad y penaliza sensores muertos (>85% ceros)
    df["utilidad"] = (df["media"] * 0.6) + (df["std"].fillna(0) * 0.4)
    df.loc[df["pct_ceros"] > 85, "utilidad"] *= 0.1

    df = df.sort_values("utilidad", ascending=False).reset_index(drop=True)
    df["accion"] = ["CONSERVAR" if i < limite else "ELIMINAR" for i in range(len(df))]
    return df


def main():
    client = MongoClient(MONGO_URI)
    db = client[DB_NAME]

    for col, titulo, limite in [
        ("trafikoa", f"TRAFIKOA (Objetivo: {MAX_TRAFICO})", MAX_TRAFICO),
        ("oinezkoak", f"OINEZKOAK (Objetivo: {MAX_PEATONES})", MAX_PEATONES),
    ]:
        df = evaluar_sensores(db, col, limite)
        print("\n" + "=" * 92)
        print(f"  {titulo}  |  Actuales en BD: {len(df)}  ->  A eliminar: {max(0, len(df) - limite)}")
        print("=" * 92)
        if df.empty:
            continue

        print(f"  {'ACCION':<10} {'ID':<5} {'NOMBRE':<30} {'MEDIA':>7} {'MAX':>6} {'%CEROS':>7} {'COORD (X, Z)'}")
        print("  " + "-" * 88)
        for _, r in df.iterrows():
            coords = f"({int(r['x'])}, {int(r['z'])})" if pd.notna(r["x"]) else "(-, -)"
            nombre = str(r["nombre"])[:28]
            print(
                f"  {r['accion']:<10} {r['id']:<5} {nombre:<30} "
                f"{r['media']:>7.1f} {r['maximo']:>6.0f} {r['pct_ceros']:>6.1f}% {coords}"
            )


if __name__ == "__main__":
    main()