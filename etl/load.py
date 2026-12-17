# etl/load.py
import os
import time
from pathlib import Path
import pandas as pd
from pymongo import ASCENDING, MongoClient, UpdateOne

from etl.extract import cargar_coleccion
from etl.kalitatea import auditar_calidad_peatones, auditar_calidad_trafico
from etl.transform import (
    inprimatu_etl_laburpena,
    kargatu_sentsore_katalogoa,
    limpiar_buses,
    limpiar_hiria,
    limpiar_peatones,
    limpiar_trafico,
)

BASE_DATA = Path(__file__).resolve().parent.parent / "data"
DIR_PROCESSED = BASE_DATA / "processed"  # Capa Silver
DIR_GOLD = BASE_DATA / "gold"            # Capa Gold
MONGO_URI = os.getenv("MONGO_URI", "mongodb://192.168.223.11:27017")
DB_NAME = os.getenv("DB_NAME", "smartcity_donostia")


def obtener_ultimo_timestamp(nombre_coleccion: str):
    """Consulta en MongoDB el timestamp más reciente ya procesado (watermark)."""
    with MongoClient(MONGO_URI) as client:
        col = client[DB_NAME][nombre_coleccion]
        ultimo = col.find_one(sort=[("timestamp", -1)], projection={"timestamp": 1, "_id": 0})
        if ultimo and ultimo.get("timestamp") is not None:
            return pd.to_datetime(ultimo["timestamp"])
    return None


def _preparar_registros_bson(df: pd.DataFrame) -> list[dict]:
    df_mongo = df.copy()
    for col in df_mongo.select_dtypes(include=["datetimetz", "datetime64[ns]", "datetime"]).columns:
        df_mongo[col] = df_mongo[col].astype(object).where(df_mongo[col].notna(), None)
        df_mongo[col] = df_mongo[col].apply(
            lambda x: x.to_pydatetime() if hasattr(x, "to_pydatetime") else x
        )
    df_mongo = df_mongo.astype(object).where(pd.notna(df_mongo), None)
    return df_mongo.to_dict(orient="records")


def guardar_mongo(
    df: pd.DataFrame,
    nombre_coleccion: str,
    claves_upsert: list[str] = None,
    batch_size: int = 10_000,
    reemplazar: bool = True,
) -> int:
    """Guarda en MongoDB: si reemplazar=False y hay claves_upsert, hace upsert incremental."""
    if df.empty:
        return 0

    registros = _preparar_registros_bson(df)

    with MongoClient(MONGO_URI) as client:
        col = client[DB_NAME][nombre_coleccion]

        if reemplazar:
            col.delete_many({})
            for i in range(0, len(registros), batch_size):
                col.insert_many(registros[i : i + batch_size], ordered=False)
        elif claves_upsert:
            for i in range(0, len(registros), batch_size):
                lote = registros[i : i + batch_size]
                ops = [
                    UpdateOne({k: doc[k] for k in claves_upsert}, {"$set": doc}, upsert=True)
                    for doc in lote
                ]
                col.bulk_write(ops, ordered=False)
        else:
            for i in range(0, len(registros), batch_size):
                col.insert_many(registros[i : i + batch_size], ordered=False)

        if "sensor_id" in df.columns and "timestamp" in df.columns:
            col.create_index([("sensor_id", ASCENDING), ("timestamp", ASCENDING)])
        elif "zona" in df.columns and "hora" in df.columns:
            col.create_index([("zona", ASCENDING), ("hora", ASCENDING)])
        elif "timestamp" in df.columns:
            col.create_index([("timestamp", ASCENDING)])

    return len(registros)


def actualizar_parquet(
    df_nuevo: pd.DataFrame,
    nombre: str,
    claves_dedup: list[str] = None,
    directorio: Path = DIR_PROCESSED,
    incremental: bool = True,
) -> pd.DataFrame:
    """Fusiona datos nuevos con el Parquet existente (si incremental=True) y lo guarda."""
    directorio.mkdir(parents=True, exist_ok=True)
    ruta = directorio / f"{nombre}.parquet"

    if incremental and ruta.exists() and not df_nuevo.empty:
        df_existente = pd.read_parquet(ruta)
        df_total = pd.concat([df_existente, df_nuevo], ignore_index=True)
        if claves_dedup:
            df_total = df_total.drop_duplicates(subset=claves_dedup, keep="last")
    else:
        df_total = df_nuevo

    if not df_total.empty:
        df_total.to_parquet(ruta, index=False)
    return df_total


def generar_capa_gold(df_t: pd.DataFrame, df_p: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Construye tablas agregadas (Gold) sobre todo el histórico limpio."""
    gold = {}
    if not df_t.empty:
        gold["gold_trafikoa_auzo_orduka"] = (
            df_t.groupby(["zona", "dia_semana", "es_finde", "hora"], as_index=False)
            .agg(
                sentsore_kop=("sensor_id", "nunique"),
                batezbesteko_fluxua=("count", "mean"),
                max_fluxua=("count", "max"),
                batezbesteko_abiadura=("avg_speed_kmh", "mean"),
                pilaketa_indizea=("indice_congestion", "mean"),
            )
            .round(2)
        )

    if not df_p.empty:
        gold["gold_oinezkoak_auzo_orduka"] = (
            df_p.groupby(["zona", "dia_semana", "es_finde", "hora"], as_index=False)
            .agg(
                sentsore_kop=("sensor_id", "nunique"),
                batezbesteko_fluxua=("count", "mean"),
                max_fluxua=("count", "max"),
            )
            .round(2)
        )
    return gold


def ejecutar_etl(incremental: bool = True, guardar_en_mongo: bool = True) -> dict:
    """Ejecuta el pipeline ETL en modo incremental (solo datos nuevos) o completo."""
    t0 = time.perf_counter()
    katalogoa = kargatu_sentsore_katalogoa()
    ids_t = {s["id"] for s in katalogoa.get("trafikoa", [])}
    ids_p = {s["id"] for s in katalogoa.get("oinezkoak", [])}

    # 1. WATERMARKS (solo si incremental=True)
    margen = pd.Timedelta(minutes=15)
    wm_t = (obtener_ultimo_timestamp("trafikoa_garbia") - margen) if incremental else None
    wm_p = (obtener_ultimo_timestamp("oinezkoak_garbia") - margen) if incremental else None
    wm_h = (obtener_ultimo_timestamp("hiria_garbia") - margen) if incremental else None

    modo_txt = "INCREMENTAL" if (incremental and wm_t is not None) else "FULL-REFRESH (Osoa)"
    print(f"\n  [ETL MODUA: {modo_txt}]")
    if wm_t is not None:
        print(f"  • Trafikoa watermark : {wm_t}")
    if wm_p is not None:
        print(f"  • Oinezkoak watermark: {wm_p}")

    # 2. EXTRACT (Bronze)
    raw_t = cargar_coleccion("trafikoa", desde_timestamp=wm_t)
    raw_p = cargar_coleccion("oinezkoak", desde_timestamp=wm_p)
    raw_b = cargar_coleccion("buses")
    raw_h = cargar_coleccion("hiria", desde_timestamp=wm_h)
    raw_c = cargar_coleccion("eguraldia", desde_timestamp=wm_h)

    # 3. DATA QUALITY AUDIT
    warn_t, rej_t, kpis_t = auditar_calidad_trafico(raw_t, ids_t)
    warn_p, rej_p, kpis_p = auditar_calidad_peatones(raw_p, ids_p)

    # 4. TRANSFORM (Silver del lote nuevo)
    df_t_nuevo = limpiar_trafico(raw_t)
    df_p_nuevo = limpiar_peatones(raw_p)
    df_b_nuevo = limpiar_buses(raw_b)
    df_h_nuevo = limpiar_hiria(raw_h, raw_c)

    # 5. LOAD SILVER (Parquet acumulado + Upsert incremental en MongoDB)
    es_inc_t = incremental and wm_t is not None
    es_inc_p = incremental and wm_p is not None
    es_inc_h = incremental and wm_h is not None

    df_t_total = actualizar_parquet(df_t_nuevo, "trafikoa", ["sensor_id", "timestamp"], incremental=es_inc_t)
    df_p_total = actualizar_parquet(df_p_nuevo, "oinezkoak", ["sensor_id", "timestamp"], incremental=es_inc_p)
    df_h_total = actualizar_parquet(df_h_nuevo, "hiria", ["timestamp"], incremental=es_inc_h)
    if not df_b_nuevo.empty:
        actualizar_parquet(df_b_nuevo, "buses", ["line_id", "timestamp"], incremental=False)

    mongo_counts = {}
    if guardar_en_mongo:
        if not df_t_nuevo.empty:
            mongo_counts["trafikoa_garbia"] = guardar_mongo(
                df_t_nuevo, "trafikoa_garbia", ["sensor_id", "timestamp"], reemplazar=not es_inc_t
            )
        if not df_p_nuevo.empty:
            mongo_counts["oinezkoak_garbia"] = guardar_mongo(
                df_p_nuevo, "oinezkoak_garbia", ["sensor_id", "timestamp"], reemplazar=not es_inc_p
            )
        if not df_h_nuevo.empty:
            mongo_counts["hiria_garbia"] = guardar_mongo(
                df_h_nuevo, "hiria_garbia", ["timestamp"], reemplazar=not es_inc_h
            )

        # Incidencias y KPIs siempre se añaden (append) sin borrar historial
        for col_inc, df_inc in [
            ("trafikoa_warnings", warn_t),
            ("trafikoa_rejected", rej_t),
            ("oinezkoak_warnings", warn_p),
            ("oinezkoak_rejected", rej_p),
        ]:
            if not df_inc.empty:
                mongo_counts[col_inc] = guardar_mongo(df_inc, col_inc, reemplazar=False)

        df_logs = pd.DataFrame([k for k in (kpis_t, kpis_p) if k])
        if not df_logs.empty:
            guardar_mongo(df_logs, "etl_quality_logs", reemplazar=False)

    # 6. AGGREGATE & LOAD GOLD (siempre sobre el histórico completo de Parquet)
    gold_datasets = generar_capa_gold(df_t_total, df_p_total)
    for nombre_gold, df_g in gold_datasets.items():
        if not df_g.empty:
            actualizar_parquet(df_g, nombre_gold, directorio=DIR_GOLD, incremental=False)
            if guardar_en_mongo:
                mongo_counts[nombre_gold] = guardar_mongo(df_g, nombre_gold, reemplazar=True)

    elapsed = time.perf_counter() - t0

    if not df_t_nuevo.empty or not df_p_nuevo.empty:
        inprimatu_etl_laburpena(
            df_t_nuevo,
            df_p_nuevo,
            errenkada_gordinak_t=len(raw_t),
            errenkada_gordinak_p=len(raw_p),
            denbora_seg=elapsed,
        )
    else:
        print(f"  Ez dago erregistro berririk ({elapsed:.2f} s).\n")

    if mongo_counts:
        print(f"  MongoDB eguneratuta ({DB_NAME}):")
        for col_nombre, total in mongo_counts.items():
            print(f"  • {col_nombre:<26} ({total:,} dokumentu prozesatuta)".replace(",", "."))
        print()

    return {"trafikoa": df_t_total, "oinezkoak": df_p_total, "hiria": df_h_total, **gold_datasets}


if __name__ == "__main__":
    ejecutar_etl(incremental=True, guardar_en_mongo=True)