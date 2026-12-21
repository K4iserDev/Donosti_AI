# etl/load.py
import os
import time
from pathlib import Path
import numpy as np
import pandas as pd
from pymongo import ASCENDING, UpdateOne
from etl.mongo import DB_NAME, db

from etl.export import cargar_coleccion
from etl.kalitatea import REGLAS, auditar_calidad, auditar_calidad_peatones, auditar_calidad_trafico
from etl.transform import (
    inprimatu_etl_laburpena,
    kargatu_sentsore_katalogoa,
    limpiar_bicis,
    limpiar_buses,
    limpiar_eventos,
    limpiar_hiria,
    limpiar_parkings,
    limpiar_peatones,
    limpiar_trafico,
)

BASE_DATA = Path(__file__).resolve().parent.parent / "data"
DIR_PROCESSED = BASE_DATA / "processed"  # Capa Silver
DIR_GOLD = BASE_DATA / "gold"            # Capa Gold
MARGEN = pd.Timedelta(minutes=15)
CONTEXTO = pd.Timedelta(days=7)
# Máximo de datos nuevos por ciclo: si hay retraso, se recupera por tramos y no se agota la memoria
VENTANA = pd.Timedelta(days=3)


def obtener_ultimo_timestamp(nombre_coleccion: str):
    """Consulta en MongoDB el timestamp más reciente ya procesado (watermark)."""
    col = db[nombre_coleccion]
    ultimo = col.find_one(
        sort=[("timestamp", -1)],
        projection={"timestamp": 1, "_id": 0}
    )
    if ultimo and ultimo.get("timestamp") is not None:
        return pd.to_datetime(ultimo["timestamp"])
    return None


def _leer_bronze(nombre: str, marca, contexto: pd.Timedelta = CONTEXTO):
    """Lee lo nuevo más un contexto (7 días por defecto, para percentiles e interpolación)."""
    desde = None if marca is None else marca - contexto
    hasta = None if marca is None else marca + VENTANA
    if marca is not None:
        # Si hubo un parón mayor que la ventana, se salta hasta el siguiente dato que exista
        siguiente = db[nombre].find_one(
            {"timestamp": {"$gt": marca.strftime("%Y-%m-%dT%H:%M:%S")}}, sort=[("timestamp", 1)]
        )
        if siguiente and pd.Timestamp(siguiente["timestamp"]) >= hasta:
            hasta = pd.Timestamp(siguiente["timestamp"]) + VENTANA
    return cargar_coleccion(nombre, desde_timestamp=desde, hasta_timestamp=hasta)


def guardar_incidencias(dataset: str, df_warnings: pd.DataFrame, df_rejected: pd.DataFrame) -> dict:
    """Guarda avisos y rechazos con upsert, para no repetirlos en cada ciclo."""
    claves = REGLAS[dataset][0]
    return {
        f"{dataset}_{tipo}": guardar_mongo(df, f"{dataset}_{tipo}", [*claves, motivo], reemplazar=False)
        for tipo, df, motivo in [("warnings", df_warnings, "motivo_warning"), ("rejected", df_rejected, "motivo_rechazo")]
        if not df.empty
    }


def _solo_recientes(df: pd.DataFrame, marca) -> pd.DataFrame:
    """Descarta el contexto antiguo y deja lo posterior a la marca (con margen)."""
    if marca is None or df.empty:
        return df
    fechas = pd.to_datetime(df["timestamp"], format="mixed", errors="coerce")
    return df[fechas >= marca - MARGEN].reset_index(drop=True)


def _marca(nombre: str, incremental: bool):
    """Última fecha procesada. None obliga a reprocesar todo."""
    if not incremental or not (DIR_PROCESSED / f"{nombre}.parquet").exists():
        return None
    return obtener_ultimo_timestamp(f"{nombre}_garbia")


def _hay_datos_nuevos(df: pd.DataFrame, marca) -> bool:
    if df.empty:
        return False
    if marca is None:
        return True
    return pd.to_datetime(df["timestamp"], format="mixed", errors="coerce").max() > marca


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

    col = db[nombre_coleccion]

    if reemplazar:
        col.delete_many({})
        for i in range(0, len(registros), batch_size):
            col.insert_many(registros[i : i + batch_size], ordered=False)
    elif claves_upsert:
        col.create_index([(k, ASCENDING) for k in claves_upsert])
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
        # 1. Velocidad × coches: así los intervalos sin coches pesan 0 en la media
        df_t = df_t.assign(_vel_x_coches=df_t["avg_speed_kmh"] * df_t["count"])

        tabla = (
            df_t.groupby(["zona", "dia_semana", "es_finde", "hora"], as_index=False)
            .agg(
                sentsore_kop=("sensor_id", "nunique"),
                batezbesteko_fluxua=("count", "mean"),
                max_fluxua=("count", "max"),
                _vel_x_coches=("_vel_x_coches", "sum"),   # 2. Sumar
                _coches=("count", "sum"),
                pilaketa_indizea=("indice_congestion", "mean"),
            )
        )
        # 3. Dividir. Si no pasó ningún coche en todo el grupo, queda vacío y no se divide entre 0
        tabla["batezbesteko_abiadura"] = tabla["_vel_x_coches"] / tabla["_coches"].replace(0, np.nan)
        gold["gold_trafikoa_auzo_orduka"] = tabla.drop(columns=["_vel_x_coches", "_coches"]).round(2)
        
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
        

def generar_gold_movilidad(df_park: pd.DataFrame, df_bici: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Gold de parkings y bicis: perfil medio por zona, día de la semana y hora."""
    gold = {}
    if not df_park.empty:
        gold["gold_aparkalekuak_auzo_orduka"] = (
            df_park.groupby(["zona", "dia_semana", "es_finde", "hora"], as_index=False)
            .agg(
                aparkaleku_kop=("parking_id", "nunique"),
                plazak=("capacity", "mean"),
                okupazio_ehunekoa=("occupancy_pct", "mean"),
                beteta_ehunekoa=("lleno", "mean"),
            )
            .round(2)
        )
    if not df_bici.empty:
        gold["gold_bizikletak_auzo_orduka"] = (
            df_bici.groupby(["zona", "dia_semana", "es_finde", "hora"], as_index=False)
            .agg(
                geltoki_kop=("station_id", "nunique"),
                bizikletak=("bikes", "mean"),
                okupazio_ehunekoa=("occupancy_pct", "mean"),
                hutsik_ehunekoa=("sin_bicis", "mean"),
                beteta_ehunekoa=("sin_huecos", "mean"),
                hartuak=("takes", "mean"),
                itzuliak=("returns", "mean"),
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

    # 1. WATERMARKS (None = primera vez o reproceso completo)
    wm_t = _marca("trafikoa", incremental)
    wm_p = _marca("oinezkoak", incremental)
    wm_h = _marca("hiria", incremental)
    wm_b = _marca("autobusak", incremental)
    wm_k = _marca("aparkalekuak", incremental)
    wm_z = _marca("bizikletak", incremental)

    # 2. EXTRACT (Bronze)
    raw_t = _leer_bronze("trafikoa", wm_t)
    raw_p = _leer_bronze("oinezkoak", wm_p)
    raw_h = _leer_bronze("hiria", wm_h)
    # Buses, parkings y bicis no necesitan 7 días de contexto: solo lo nuevo
    raw_b = _leer_bronze("autobusak", wm_b, MARGEN)
    raw_k = _leer_bronze("aparkalekuak", wm_k, MARGEN)
    raw_z = _leer_bronze("bizikletak", wm_z, MARGEN)

    pares = [(raw_t, wm_t), (raw_p, wm_p), (raw_h, wm_h), (raw_b, wm_b), (raw_k, wm_k), (raw_z, wm_z)]
    if not any(_hay_datos_nuevos(df, wm) for df, wm in pares):
        print("  Ez dago erregistro berririk.")
        return {}

    raw_c = cargar_coleccion("eguraldia")
    raw_e = cargar_coleccion("ekitaldiak")  # pocos registros: se reprocesan enteros

    # 3. DATA QUALITY AUDIT (solo lo reciente)
    nuevo_t = _solo_recientes(raw_t, wm_t)
    nuevo_p = _solo_recientes(raw_p, wm_p)
    warn_t, rej_t, kpis_t = auditar_calidad_trafico(nuevo_t, ids_t)
    warn_p, rej_p, kpis_p = auditar_calidad_peatones(nuevo_p, ids_p)

    auditorias = {
        nombre: auditar_calidad(_solo_recientes(raw, wm), nombre)
        for nombre, raw, wm in [("autobusak", raw_b, wm_b), ("aparkalekuak", raw_k, wm_k),
                                ("bizikletak", raw_z, wm_z), ("hiria", raw_h, wm_h)]
    }

    # 4. TRANSFORM (se limpia con contexto y se recorta después)
    df_t_nuevo = _solo_recientes(limpiar_trafico(raw_t), wm_t)
    df_p_nuevo = _solo_recientes(limpiar_peatones(raw_p), wm_p)
    df_b_nuevo = _solo_recientes(limpiar_buses(raw_b), wm_b)
    df_h_nuevo = _solo_recientes(limpiar_hiria(raw_h, raw_c), wm_h)
    df_k_nuevo = _solo_recientes(limpiar_parkings(raw_k, katalogoa), wm_k)
    df_z_nuevo = _solo_recientes(limpiar_bicis(raw_z, katalogoa), wm_z)
    df_e = limpiar_eventos(raw_e, katalogoa)

    # 5. LOAD SILVER (Parquet acumulado + Upsert incremental en MongoDB)
    es_inc_t = incremental and wm_t is not None
    es_inc_p = incremental and wm_p is not None
    es_inc_h = incremental and wm_h is not None
    es_inc_b = incremental and wm_b is not None
    es_inc_k = incremental and wm_k is not None
    es_inc_z = incremental and wm_z is not None

    df_t_total = actualizar_parquet(df_t_nuevo, "trafikoa", ["sensor_id", "timestamp"], incremental=es_inc_t)
    df_p_total = actualizar_parquet(df_p_nuevo, "oinezkoak", ["sensor_id", "timestamp"], incremental=es_inc_p)
    df_h_total = actualizar_parquet(df_h_nuevo, "hiria", ["timestamp"], incremental=es_inc_h)
    df_b_total = actualizar_parquet(df_b_nuevo, "autobusak", ["line_id", "timestamp"], incremental=es_inc_b)
    df_k_total = actualizar_parquet(df_k_nuevo, "aparkalekuak", ["parking_id", "timestamp"], incremental=es_inc_k)
    df_z_total = actualizar_parquet(df_z_nuevo, "bizikletak", ["station_id", "timestamp"], incremental=es_inc_z)
    actualizar_parquet(df_e, "ekitaldiak", incremental=False)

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

        for df_n, col_n, claves, es_inc in [
            (df_b_nuevo, "autobusak_garbia", ["line_id", "timestamp"], es_inc_b),
            (df_k_nuevo, "aparkalekuak_garbia", ["parking_id", "timestamp"], es_inc_k),
            (df_z_nuevo, "bizikletak_garbia", ["station_id", "timestamp"], es_inc_z),
        ]:
            if not df_n.empty:
                mongo_counts[col_n] = guardar_mongo(df_n, col_n, claves, reemplazar=not es_inc)
        if not df_e.empty:
            mongo_counts["ekitaldiak_garbia"] = guardar_mongo(df_e, "ekitaldiak_garbia", reemplazar=True)

        # Incidencias: upsert, para no repetirlas en cada ciclo
        for col_inc, df_inc, motivo in [
            ("trafikoa_warnings", warn_t, "motivo_warning"),
            ("trafikoa_rejected", rej_t, "motivo_rechazo"),
            ("oinezkoak_warnings", warn_p, "motivo_warning"),
            ("oinezkoak_rejected", rej_p, "motivo_rechazo"),
        ]:
            if not df_inc.empty:
                mongo_counts[col_inc] = guardar_mongo(
                    df_inc, col_inc, ["sensor_id", "timestamp", motivo], reemplazar=False
                )

        for nombre, (warn, rej, _) in auditorias.items():
            mongo_counts.update(guardar_incidencias(nombre, warn, rej))

        df_logs = pd.DataFrame([k for k in (kpis_t, kpis_p, *(a[2] for a in auditorias.values())) if k])
        if not df_logs.empty:
            guardar_mongo(df_logs, "etl_quality_logs", reemplazar=False)

    # 6. AGGREGATE & LOAD GOLD (siempre sobre el histórico completo de Parquet)
    gold_datasets = generar_capa_gold(df_t_total, df_p_total)
    gold_datasets.update(generar_gold_movilidad(df_k_total, df_z_total))
    for nombre_gold, df_g in gold_datasets.items():
        if not df_g.empty:
            actualizar_parquet(df_g, nombre_gold, directorio=DIR_GOLD, incremental=False)
            if guardar_en_mongo:
                mongo_counts[nombre_gold] = guardar_mongo(df_g, nombre_gold, reemplazar=True)

    elapsed = time.perf_counter() - t0

    if not df_t_nuevo.empty and not df_p_nuevo.empty:
        inprimatu_etl_laburpena(
            df_t_nuevo,
            df_p_nuevo,
            errenkada_gordinak_t=len(nuevo_t),
            errenkada_gordinak_p=len(nuevo_p),
            denbora_seg=elapsed,
        )
    else:
        print(f"  ETL amaituta ({elapsed:.2f} s).\n")

    if mongo_counts:
        print(f"  MongoDB eguneratuta ({DB_NAME}):")
        for col_nombre, total in mongo_counts.items():
            print(f"  • {col_nombre:<26} ({total:,} dokumentu prozesatuta)".replace(",", "."))
        print()

    return {
        "trafikoa": df_t_total, "oinezkoak": df_p_total, "hiria": df_h_total,
        "autobusak": df_b_total, "aparkalekuak": df_k_total, "bizikletak": df_z_total,
        "ekitaldiak": df_e, **gold_datasets,
    }


if __name__ == "__main__":
    ejecutar_etl(incremental=True, guardar_en_mongo=True)
    