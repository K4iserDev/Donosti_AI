import os
import time
from datetime import datetime
import pandas as pd
from pymongo import MongoClient

MONGO_URI = os.getenv("MONGO_URI", "mongodb://192.168.223.11:27017")
DB_NAME = "smartcity_donostia"


def _norm_ts(val) -> str:
    if val is None:
        return ""
    dt = pd.to_datetime(val, format="mixed", errors="coerce")
    if pd.isna(dt):
        return str(val).strip()
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def obtener_nuevos_en_mongo(col, claves_vistas: set, tiene_sensor: bool = True):
    proyeccion = {"_id": 0, "timestamp": 1}
    if tiene_sensor:
        proyeccion["sensor_id"] = 1

    docs = list(col.find({}, proyeccion))
    nuevas_claves = set()
    claves_actuales = set()

    for d in docs:
        ts = _norm_ts(d.get("timestamp"))
        if not ts:
            continue
        clave = (str(d.get("sensor_id", "")).strip(), ts) if tiene_sensor else (ts,)
        claves_actuales.add(clave)
        if clave not in claves_vistas:
            nuevas_claves.add(clave)

    if not nuevas_claves:
        return [], claves_actuales

    # Traer documentos completos y filtrar exactamente por clave normalizada
    todos = list(col.find({}, {"_id": 0}))
    nuevos_docs = []
    for doc in todos:
        ts = _norm_ts(doc.get("timestamp"))
        clave = (str(doc.get("sensor_id", "")).strip(), ts) if tiene_sensor else (ts,)
        if clave in nuevas_claves:
            nuevos_docs.append(doc)

    return nuevos_docs, claves_actuales


def guardar_en_mongo_si_hay_nuevos(db, lote: dict[str, list[dict]]):
    for col_base, docs in lote.items():
        if docs:
            destino = db[f"{col_base}_nuevos"]
            destino.insert_many(docs, ordered=False)
            print(f"  -> Guardados {len(docs)} documentos en '{col_base}_nuevos'")


def vigilar_mongodb(intervalo_seg: int = 10, on_nuevos=None):
    client = MongoClient(MONGO_URI)
    db = client[DB_NAME]

    _, claves_t = obtener_nuevos_en_mongo(db["trafikoa"], set(), tiene_sensor=True)
    _, claves_p = obtener_nuevos_en_mongo(db["oinezkoak"], set(), tiene_sensor=True)
    _, claves_h = obtener_nuevos_en_mongo(db["hiria"], set(), tiene_sensor=False)

    print(f"[{datetime.now():%H:%M:%S}] Extract escuchando MongoDB cada {intervalo_seg}s...")

    while True:
        nuevos_t, claves_t = obtener_nuevos_en_mongo(db["trafikoa"], claves_t, tiene_sensor=True)
        nuevos_p, claves_p = obtener_nuevos_en_mongo(db["oinezkoak"], claves_p, tiene_sensor=True)
        nuevos_h, claves_h = obtener_nuevos_en_mongo(db["hiria"], claves_h, tiene_sensor=False)

        total_nuevos = len(nuevos_t) + len(nuevos_p) + len(nuevos_h)

        if total_nuevos > 0:
            print(
                f"[{datetime.now():%H:%M:%S}] Datos nuevos -> "
                f"trafikoa: {len(nuevos_t)}, oinezkoak: {len(nuevos_p)}, hiria: {len(nuevos_h)}"
            )
            if callable(on_nuevos):
                on_nuevos(db, {"trafikoa": nuevos_t, "oinezkoak": nuevos_p, "hiria": nuevos_h})

        time.sleep(intervalo_seg)


if __name__ == "__main__":
    vigilar_mongodb(intervalo_seg=10, on_nuevos=guardar_en_mongo_si_hay_nuevos)