import math
import os
import pandas as pd
from pymongo import MongoClient

MONGO_URI = os.getenv("MONGO_URI", "mongodb://192.168.223.11:27017")
DB_NAME = os.getenv("DB_NAME", "smartcity_donostia")

# Erreferentzia-puntu zentrala: Askatasunaren Hiribidea
REF_X, REF_Z = 222.0, -296.0


def estimar_zona(x: float, z: float) -> str:
    if pd.isna(x) or pd.isna(z):
        return "Koordenaturik gabe"
    # Primero este y oeste: si no, todo lo que está al sur acababa en Amara
    if x > 1800:
        return "Ekialdea / Intxaurrondo"
    if x > 900:
        return "Gros / Egia"
    if x < -700:
        return "Antigua / Ibaeta"
    if z > 1200:
        return "Amara Hegoaldea / Anoeta"
    if z > 300:
        return "Amara / Loiolako Erriberak"
    if z < -500:
        return "Alde Zaharra / Bulebarra"
    return "Erdialdea / Askatasunaren Hirib."


def direccion_desde_centro(x: float, z: float) -> str:
    if pd.isna(x) or pd.isna(z):
        return "-"
    dx = x - REF_X
    dz = z - REF_Z
    dist = math.hypot(dx, dz)
    if dist < 120:
        return "Erdialdea (0m)"

    # Mapan: +x Ekialdea da (Gros), +z Hegoaldea da (Amara/Anoeta)
    angulo = math.degrees(math.atan2(dz, dx))
    if -22.5 <= angulo < 22.5:
        cardinal = "E"
    elif 22.5 <= angulo < 67.5:
        cardinal = "HE"
    elif 67.5 <= angulo < 112.5:
        cardinal = "H"
    elif 112.5 <= angulo < 157.5:
        cardinal = "HM"
    elif angulo >= 157.5 or angulo < -157.5:
        cardinal = "M"
    elif -157.5 <= angulo < -112.5:
        cardinal = "IM"
    elif -112.5 <= angulo < -67.5:
        cardinal = "I"
    else:
        cardinal = "IE"

    return f"{int(round(dist, -1))}m {cardinal}"


def obtener_sensores(db, coleccion: str, tipo: str) -> tuple[pd.DataFrame, str]:
    ultimo_doc = db[coleccion].find_one(sort=[("timestamp", -1)])
    if not ultimo_doc:
        return pd.DataFrame(), "-"

    ultimo_ts = ultimo_doc["timestamp"]
    activos_ids = db[coleccion].distinct("sensor_id", {"timestamp": ultimo_ts})

    pipeline = [
        {"$match": {"sensor_id": {"$in": activos_ids}}},
        {"$sort": {"timestamp": 1}},
        {
            "$group": {
                "_id": "$sensor_id",
                "nombre": {"$last": "$sensor_name"},
                "x": {"$last": "$x"},
                "z": {"$last": "$z"},
                "media": {"$avg": "$count"},
            }
        },
    ]
    datos = list(db[coleccion].aggregate(pipeline))
    if not datos:
        return pd.DataFrame(), str(ultimo_ts)

    df = pd.DataFrame(datos).rename(columns={"_id": "id"})
    df["tipo"] = tipo
    df["zona"] = df.apply(lambda r: estimar_zona(r["x"], r["z"]), axis=1)
    df["ubicacion_rel"] = df.apply(lambda r: direccion_desde_centro(r["x"], r["z"]), axis=1)

    # Simulazioko izen lehenetsia duten sentsoreak markatu
    df["nombre_limpio"] = df["nombre"].apply(
        lambda n: f"[IZENIK GABE] {n}" if "sentsorea" in str(n).lower() else str(n)
    )
    return df, str(ultimo_ts)


def imprimir_bloque_por_zona(df: pd.DataFrame, titulo: str, ultimo_ts: str):
    print("\n" + "=" * 86)
    print(f"  {titulo}  |  Aktiboak: {len(df)}  |  Azken datua: {ultimo_ts}")
    print("=" * 86)

    if df.empty:
        print("  (Ez dago daturik erregistratuta MongoDB-n)")
        return

    for zona, grupo in df.groupby("zona"):
        grupo = grupo.sort_values("media", ascending=False)
        print(f"\n  {zona} ({len(grupo)} sentsore)")
        print("  " + "-" * 82)
        print(f"  {'ID':<5} {'SENTSOREAREN IZENA':<34} {'ERDIALDETIK':<14} {'KOORD (X, Z)':<16} {'BATAZB./5m'}")
        print("  " + "-" * 82)

        for _, r in grupo.iterrows():
            coords = f"({int(r['x'])}, {int(r['z'])})" if pd.notna(r["x"]) else "(-, -)"
            nombre = r["nombre_limpio"][:32]
            media_str = f"{r['media']:>6.1f}" if pd.notna(r["media"]) else "   NaN"
            print(
                f"  {r['id']:<5} {nombre:<34} {r['ubicacion_rel']:<14} "
                f"{coords:<16} {media_str}"
            )


def main():
    client = MongoClient(MONGO_URI)
    db = client[DB_NAME]

    df_trafico, ts_trafico = obtener_sensores(db, "trafikoa", "TRAFIKOA")
    df_peatones, ts_peatones = obtener_sensores(db, "oinezkoak", "OINEZKOAK")

    imprimir_bloque_por_zona(df_trafico, "TRAFIKO-SENTSOREEN MAPA", ts_trafico)
    imprimir_bloque_por_zona(df_peatones, "OINEZKO-SENTSOREEN MAPA", ts_peatones)

    # Amaierako laburpen-taula
    df_all = pd.concat([df_trafico, df_peatones], ignore_index=True)
    if not df_all.empty:
        print("\n" + "=" * 62)
        print("  ESTALDURAREN LABURPENA AUZOKA")
        print("=" * 62)
        resumen = df_all.groupby(["zona", "tipo"]).size().unstack(fill_value=0)
        resumen["GUZTIRA"] = resumen.sum(axis=1)
        print(resumen.to_string())
        print("=" * 62 + "\n")


if __name__ == "__main__":
    main()