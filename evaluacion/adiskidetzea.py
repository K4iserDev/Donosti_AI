# evaluacion/adiskidetzea.py
import os
from datetime import datetime, timezone
from io import StringIO
import pandas as pd
import requests
from pymongo import MongoClient

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

SMARTCITY_URL = os.getenv("SMARTCITY_URL", "http://192.168.223.10")
MONGO_URI = os.getenv("MONGO_URI", "mongodb://192.168.223.11:27017")
DB_NAME = os.getenv("DB_NAME", "smartcity_donostia")

ENDPOINTS_API = {
    "trafikoa": "/api/traffic.csv",
    "oinezkoak": "/api/pedestrians.csv",
}


def obtener_datos_api_csv(endpoint: str, desde_ts=None) -> pd.DataFrame:
    """Descarga datos en formato CSV desde la API del simulador."""
    url = f"{SMARTCITY_URL}{endpoint}"
    resp = None

    if desde_ts is not None:
        ts = pd.to_datetime(desde_ts)
        # Probamos los formatos habituales de query param (ISO con T, ISO con Z, o sin parametro)
        for fmt in ["%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%SZ"]:
            r = requests.get(url, params={"from": ts.strftime(fmt)}, timeout=30)
            if r.status_code == 200:
                resp = r
                break

    # Si ninguno de los formatos con ?from fue aceptado (o desde_ts es None), descargamos el CSV completo
    if resp is None:
        resp = requests.get(url, timeout=30)
        resp.raise_for_status()

    if not resp.text.strip():
        return pd.DataFrame()

    df = pd.read_csv(StringIO(resp.text))
    if desde_ts is not None and not df.empty and "timestamp" in df.columns:
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        df = df[df["timestamp"] >= pd.to_datetime(desde_ts)]

    return df


def reconciliar_dataset(
    nombre: str,
    endpoint: str,
    horas_ventana: int = 24,
) -> tuple[dict, pd.DataFrame]:
    """
    Compara los datos publicados en la API CSV frente a Bronze (crudo)
    y Silver (limpio) en MongoDB para una ventana reciente.
    """
    coleccion_bronze = nombre
    coleccion_silver = f"{nombre}_garbia"

    with MongoClient(MONGO_URI) as client:
        db = client[DB_NAME]
        # Buscamos el ultimo timestamp en Bronze para definir una ventana reciente
        ultimo_doc = db[coleccion_bronze].find_one(sort=[("timestamp", -1)], projection={"timestamp": 1, "_id": 0})
        if not ultimo_doc or "timestamp" not in ultimo_doc:
            return {"dataset": nombre, "error": f"No hay datos en Bronze ({coleccion_bronze})"}, pd.DataFrame()

        ts_max_db = pd.to_datetime(ultimo_doc["timestamp"])
        ts_desde = ts_max_db - pd.Timedelta(hours=horas_ventana)

        # 1. Descargar ventana desde la API
        df_api = obtener_datos_api_csv(endpoint, desde_ts=ts_desde)
        if df_api.empty:
            return {"dataset": nombre, "error": "La API no devolvio filas en la ventana"}, pd.DataFrame()

        df_api["timestamp"] = pd.to_datetime(df_api["timestamp"])
        ts_min_api = df_api["timestamp"].min()
        ts_max_api = df_api["timestamp"].max()

        # 2. Consultar Bronze y Silver en la misma ventana exacta de la API
        filtro_dt = {"timestamp": {"$gte": ts_min_api.to_pydatetime(), "$lte": ts_max_api.to_pydatetime()}}
        # Sustituye filtro_bronze en evaluacion/adiskidetzea.py por:
        filtro_bronze = {
            "$or": [
                filtro_dt,
                {
                    "timestamp": {
                        "$gte": ts_min_api.strftime("%Y-%m-%d %H:%M:%S"),
                        "$lte": ts_max_api.strftime("%Y-%m-%d %H:%M:%S"),
                    }
                },
                {
                    "timestamp": {
                        "$gte": ts_min_api.strftime("%Y-%m-%dT%H:%M:%S"),
                        "$lte": ts_max_api.strftime("%Y-%m-%dT%H:%M:%S"),
                    }
                },
            ]
        }
        df_bronze = pd.DataFrame(list(db[coleccion_bronze].find(filtro_bronze, {"_id": 0})))
        df_silver = pd.DataFrame(list(db[coleccion_silver].find(filtro_dt, {"_id": 0})))

    if not df_bronze.empty:
        df_bronze["timestamp"] = pd.to_datetime(df_bronze["timestamp"])
        df_bronze = df_bronze.drop_duplicates(subset=["sensor_id", "timestamp"], keep="last")

    if not df_silver.empty:
        df_silver["timestamp"] = pd.to_datetime(df_silver["timestamp"])

    # 3. Comparacion API vs Bronze (verifica si el collector pierde datos)
    df_api_dedup = df_api.drop_duplicates(subset=["sensor_id", "timestamp"], keep="last")
    cruce_bronze = pd.merge(
        df_api_dedup[["sensor_id", "timestamp", "count"]],
        df_bronze[["sensor_id", "timestamp", "count"]] if not df_bronze.empty else pd.DataFrame(columns=["sensor_id", "timestamp", "count"]),
        on=["sensor_id", "timestamp"],
        how="left",
        suffixes=("_api", "_bronze"),
        indicator=True,
    )
    en_bronze = cruce_bronze[cruce_bronze["_merge"] == "both"]
    perdidos_collector = len(cruce_bronze[cruce_bronze["_merge"] == "left_only"])

    # 4. Comparacion API vs Silver (verifica limpieza e imputaciones del ETL)
    cols_comp = ["sensor_id", "timestamp", "count"]
    if "avg_speed_kmh" in df_api_dedup.columns and "avg_speed_kmh" in df_silver.columns:
        cols_comp.append("avg_speed_kmh")

    cruce_silver = pd.merge(
        df_api_dedup[cols_comp],
        df_silver[cols_comp] if not df_silver.empty else pd.DataFrame(columns=cols_comp),
        on=["sensor_id", "timestamp"],
        how="left",
        suffixes=("_api", "_silver"),
        indicator=True,
    )
    en_silver = cruce_silver[cruce_silver["_merge"] == "both"].copy()
    en_silver["diff_count"] = (
        pd.to_numeric(en_silver["count_api"], errors="coerce") - en_silver["count_silver"]
    ).abs()
    modificados_etl = en_silver[en_silver["diff_count"] > 0.01]

    sensores_api = set(df_api_dedup["sensor_id"].dropna().unique())
    sensores_silver = set(df_silver["sensor_id"].dropna().unique()) if not df_silver.empty else set()

    resumen = {
        "dataset": nombre,
        "fecha_reconciliacion": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "ventana_inicio": str(ts_min_api),
        "ventana_fin": str(ts_max_api),
        "filas_unicas_api": len(df_api_dedup),
        "encontradas_en_bronze": len(en_bronze),
        "perdidas_en_collector": perdidos_collector,
        "cobertura_collector_pct": round((len(en_bronze) / max(len(df_api_dedup), 1)) * 100, 2),
        "encontradas_en_silver": len(en_silver),
        "descartadas_por_etl": len(en_bronze) - len(en_silver),
        "imputadas_o_corregidas_etl": len(modificados_etl),
        "exactitud_silver_pct": round(((len(en_silver) - len(modificados_etl)) / max(len(en_silver), 1)) * 100, 2),
        "sensores_solo_en_api": sorted(list(sensores_api - sensores_silver)),
    }

    return resumen, modificados_etl


if __name__ == "__main__":
    for ds, ep in ENDPOINTS_API.items():
        resumen, df_diff = reconciliar_dataset(ds, ep, horas_ventana=24)
        print(f"\n=== ADISKIDETZEA / RECONCILIACION: {ds.upper()} (API vs BRONZE vs SILVER) ===")
        for k, v in resumen.items():
            print(f"  • {k:<28}: {v}")

        if not df_diff.empty:
            print(f"\n  Registros corregidos/imputados por el ETL respecto a la API ({len(df_diff)}):")
            print(df_diff[["sensor_id", "timestamp", "count_api", "count_silver", "diff_count"]].head(10).to_string(index=False))
    print()