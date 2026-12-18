# etl/reprocesar.py
"""Vuelve a limpiar todo el histórico con las reglas actuales de transform.py.

Va por tramos para no agotar la memoria y no vacía las colecciones. Si se corta,
se puede lanzar otra vez. El ETL normal debe estar parado mientras tanto.
"""
import os
import time

import pandas as pd

from etl.export import METADATOS, cargar_coleccion
from etl.kalitatea import REGLAS, auditar_calidad
from etl.load import (
    CONTEXTO,
    DIR_GOLD,
    DIR_PROCESSED,
    MARGEN,
    actualizar_parquet,
    generar_capa_gold,
    generar_gold_movilidad,
    guardar_incidencias,
    guardar_mongo,
)
from etl.mongo import db
from etl.transform import (
    limpiar_bicis,
    limpiar_buses,
    limpiar_hiria,
    limpiar_parkings,
    limpiar_peatones,
    limpiar_trafico,
)

TRAMO = pd.Timedelta(days=14)


def reprocesar(nombre: str, limpiar, claves: list[str], contexto: pd.Timedelta) -> pd.DataFrame:
    t0 = time.perf_counter()
    primero = db[nombre].find_one({"timestamp": {"$nin": [None, ""]}}, sort=[("timestamp", 1)])
    ultimo = db[nombre].find_one({"timestamp": {"$nin": [None, ""]}}, sort=[("timestamp", -1)])
    if not primero:
        print(f"  {nombre}: sin datos")
        return pd.DataFrame()

    inicio, fin = pd.Timestamp(primero["timestamp"]), pd.Timestamp(ultimo["timestamp"])
    partes = []
    while inicio <= fin:
        siguiente = inicio + TRAMO
        bruto = cargar_coleccion(nombre, desde_timestamp=inicio - contexto, hasta_timestamp=siguiente)
        if not bruto.empty:
            if nombre in REGLAS:
                avisos, rechazos, _ = auditar_calidad(bruto, nombre)
                guardar_incidencias(nombre, avisos, rechazos)
            limpio = limpiar(bruto)
            limpio = limpio[limpio["timestamp"] >= inicio].reset_index(drop=True)
            guardar_mongo(limpio, f"{nombre}_garbia", claves, reemplazar=False)
            partes.append(limpio)
        print(f"  {nombre}: hasta {min(siguiente, fin):%Y-%m-%d}", flush=True)
        inicio = siguiente

    db[f"{nombre}_garbia"].update_many(
        {"_source": {"$exists": True}}, {"$unset": {m: "" for m in METADATOS}}
    )

    total = pd.concat(partes, ignore_index=True)
    # Se escribe aparte y se cambia al final: nunca queda un Parquet a medias
    DIR_PROCESSED.mkdir(parents=True, exist_ok=True)
    temporal = DIR_PROCESSED / f"{nombre}.parquet.tmp"
    total.to_parquet(temporal, index=False)
    os.replace(temporal, DIR_PROCESSED / f"{nombre}.parquet")
    print(f"  {nombre}: {len(total):,} filas en {time.perf_counter() - t0:.0f} s", flush=True)
    return total


def main():
    clima = cargar_coleccion("eguraldia")

    df_t = reprocesar("trafikoa", limpiar_trafico, ["sensor_id", "timestamp"], CONTEXTO)
    df_p = reprocesar("oinezkoak", limpiar_peatones, ["sensor_id", "timestamp"], CONTEXTO)
    gold = generar_capa_gold(df_t, df_p)
    del df_t, df_p

    reprocesar("hiria", lambda d: limpiar_hiria(d, clima), ["timestamp"], MARGEN)
    reprocesar("autobusak", limpiar_buses, ["line_id", "timestamp"], MARGEN)
    df_k = reprocesar("aparkalekuak", limpiar_parkings, ["parking_id", "timestamp"], MARGEN)
    df_z = reprocesar("bizikletak", limpiar_bicis, ["station_id", "timestamp"], MARGEN)
    gold.update(generar_gold_movilidad(df_k, df_z))

    for nombre, df in gold.items():
        actualizar_parquet(df, nombre, directorio=DIR_GOLD, incremental=False)
        guardar_mongo(df, nombre, reemplazar=True)

    print("REPROCESADO COMPLETO")


if __name__ == "__main__":
    main()
