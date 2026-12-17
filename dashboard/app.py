# dashboard/app.py
import os
from datetime import datetime
from pathlib import Path
import pandas as pd
import streamlit as st
from pymongo import MongoClient

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from evaluacion.adiskidetzea import ENDPOINTS_API, reconciliar_dataset

# ==============================================================================
# CONFIGURACIÓN GENERAL Y CONEXIÓN
# ==============================================================================
st.set_page_config(
    page_title="Donostia Smart City — Monitor ETL y Movilidad",
    page_icon="🚦",
    layout="wide",
    initial_sidebar_state="expanded",
)

MONGO_URI = os.getenv("MONGO_URI", "mongodb://192.168.223.11:27017")
DB_NAME = os.getenv("DB_NAME", "smartcity_donostia")
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

TEXTOS = {
    "es": {
        "title": "Donostia Smart City — Observabilidad ETL y Movilidad",
        "subtitle": "Arquitectura Medallion (Bronze / Silver / Gold) · MongoDB & Parquet · Reconciliación en vivo",
        "lang_label": "Idioma / Hizkuntza",
        "autorefresh": "Auto-refresco en vivo",
        "refresh_sec": "Intervalo (segundos)",
        "refresh_now": "Refrescar datos ahora",
        "tab_overview": "1. Resumen y Zonas",
        "tab_sensors": "2. Explorador de Sensores",
        "tab_context": "3. Contexto y Cuellos de Botella",
        "tab_audit": "4. Auditoría y Reconciliación",
        "no_data": "No hay documentos disponibles en esta colección para el rango seleccionado.",
    },
    "eu": {
        "title": "Donostia Smart City — ETL Behaketa eta Mugikortasuna",
        "subtitle": "Medallion Arkitektura (Bronze / Silver / Gold) · MongoDB & Parquet · Zuzeneko adiskidetzea",
        "lang_label": "Hizkuntza / Idioma",
        "autorefresh": "Auto-eguneratzea zuzenean",
        "refresh_sec": "Tartea (segundoak)",
        "refresh_now": "Datuak orain eguneratu",
        "tab_overview": "1. Laburpena eta Auzoak",
        "tab_sensors": "2. Sentsoreen Arakatzailea",
        "tab_context": "3. Testuingurua eta Botila-lepoak",
        "tab_audit": "4. Auditoria eta Adiskidetzea",
        "no_data": "Ez dago dokumenturik bilduma honetan hautatutako tartean.",
    },
}


# ==============================================================================
# ACCESO A MONGODB Y CARGA DE DATOS
# ==============================================================================
@st.cache_resource
def get_mongo_db():
    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
    return client[DB_NAME]


@st.cache_data(ttl=10, show_spinner=False)
def cargar_coleccion(nombre_coleccion: str, limite: int = 50000, _nonce: int = 0) -> pd.DataFrame:
    db = get_mongo_db()
    if nombre_coleccion not in db.list_collection_names():
        return pd.DataFrame()

    cursor = db[nombre_coleccion].find({}, {"_id": 0}).sort("timestamp", -1).limit(limite)
    docs = list(cursor)
    if not docs:
        return pd.DataFrame()

    df = pd.DataFrame(docs)
    for col_ts in ["timestamp", "time"]:
        if col_ts in df.columns:
            df[col_ts] = pd.to_datetime(df[col_ts], errors="coerce")
    if "timestamp" in df.columns:
        df = df.sort_values("timestamp")
    return df


@st.cache_data(ttl=30, show_spinner="Reconciliando API vs. Bronze vs. Silver...")
def cargar_reconciliacion_api(horas_ventana: int = 24, _nonce: int = 0) -> tuple[list[dict], pd.DataFrame]:
    """Ejecuta la reconciliación de la API frente a Bronze y Silver con caché temporal."""
    resumenes = []
    incidencias_frames = []

    for ds, ep in ENDPOINTS_API.items():
        try:
            resumen, df_diff = reconciliar_dataset(ds, ep, horas_ventana=horas_ventana)
        except Exception as exc:
            resumen = {"dataset": ds, "error": str(exc)}
            df_diff = pd.DataFrame()

        resumenes.append(resumen)
        if not df_diff.empty:
            df_copia = df_diff.copy()
            df_copia.insert(0, "dataset", ds)
            incidencias_frames.append(df_copia)

    df_incidencias = (
        pd.concat(incidencias_frames, ignore_index=True)
        if incidencias_frames
        else pd.DataFrame()
    )
    return resumenes, df_incidencias


def obtener_conteos_capas() -> dict[str, int]:
    db = get_mongo_db()
    colecciones = [
        "trafikoa",
        "trafikoa_garbia",
        "oinezkoak",
        "oinezkoak_garbia",
        "hiria_garbia",
        "trafikoa_warnings",
        "gold_trafikoa_auzo_orduka",
        "gold_oinezkoak_auzo_orduka",
    ]
    existentes = set(db.list_collection_names())
    return {col: (db[col].count_documents({}) if col in existentes else 0) for col in colecciones}


# ==============================================================================
# BARRA LATERAL (IDIOMA, REFRESCO Y ESTADO DEL SISTEMA)
# ==============================================================================
if "data_nonce" not in st.session_state:
    st.session_state.data_nonce = 0
if "reconcil_nonce" not in st.session_state:
    st.session_state.reconcil_nonce = 0

with st.sidebar:
    idioma = st.radio(
        TEXTOS["es"]["lang_label"],
        options=["es", "eu"],
        format_func=lambda x: "Español" if x == "es" else "Euskara",
        horizontal=True,
    )
    t = TEXTOS[idioma]

    st.divider()
    auto_refresh = st.toggle(t["autorefresh"], value=False)
    refresh_interval = st.slider(t["refresh_sec"], min_value=6, max_value=60, value=6, step=2)

    if st.button(t["refresh_now"], use_container_width=True):
        st.session_state.data_nonce += 1
        cargar_coleccion.clear()
        st.rerun()

    st.divider()
    st.caption(f"MongoDB: `{MONGO_URI}`")
    st.caption(f"BD: `{DB_NAME}`")
    st.caption(f"Última carga UI: `{datetime.now().strftime('%H:%M:%S')}`")

# Auto-refresco nativo de Streamlit cuando está activado
if auto_refresh:
    try:
        @st.fragment(run_every=refresh_interval)
        def _ticker():
            pass
        _ticker()
    except Exception:
        pass


# ==============================================================================
# CABECERA Y CARGA PRINCIPAL
# ==============================================================================
st.title(t["title"])
st.caption(t["subtitle"])

nonce = st.session_state.data_nonce
df_trafico_silver = cargar_coleccion("trafikoa_garbia", limite=60000, _nonce=nonce)
df_peatones_silver = cargar_coleccion("oinezkoak_garbia", limite=40000, _nonce=nonce)
df_ciudad_silver = cargar_coleccion("hiria_garbia", limite=10000, _nonce=nonce)
df_warnings = cargar_coleccion("trafikoa_warnings", limite=5000, _nonce=nonce)
df_gold_trafico = cargar_coleccion("gold_trafikoa_auzo_orduka", limite=20000, _nonce=nonce)
df_gold_peatones = cargar_coleccion("gold_oinezkoak_auzo_orduka", limite=20000, _nonce=nonce)

conteos = obtener_conteos_capas()

# KPIs superiores globales
k1, k2, k3, k4 = st.columns(4)
k1.metric("Bronze Tráfico (`trafikoa`)", f"{conteos['trafikoa']:,}")
k2.metric("Silver Tráfico (`trafikoa_garbia`)", f"{conteos['trafikoa_garbia']:,}")
k3.metric("Silver Peatones (`oinezkoak_garbia`)", f"{conteos['oinezkoak_garbia']:,}")
k4.metric("Gold Horario Zonas", f"{conteos['gold_trafikoa_auzo_orduka'] + conteos['gold_oinezkoak_auzo_orduka']:,}")


# ==============================================================================
# PESTAÑAS DEL DASHBOARD
# ==============================================================================
tab1, tab2, tab3, tab4 = st.tabs([
    t["tab_overview"],
    t["tab_sensors"],
    t["tab_context"],
    t["tab_audit"],
])

# ------------------------------------------------------------------------------
# PESTAÑA 1: RESUMEN Y ZONAS
# ------------------------------------------------------------------------------
with tab1:
    st.subheader("Flujo y Velocidad por Zona (Capa Silver / Gold)")
    if df_trafico_silver.empty:
        st.info(t["no_data"])
    else:
        col_a, col_b = st.columns(2)
        with col_a:
            if "zona" in df_trafico_silver.columns and "count" in df_trafico_silver.columns:
                resumen_zona = (
                    df_trafico_silver.groupby("zona", dropna=False)
                    .agg(
                        sensores=("sensor_id", "nunique"),
                        flujo_medio=("count", "mean"),
                        velocidad_media=("avg_speed_kmh", "mean") if "avg_speed_kmh" in df_trafico_silver.columns else ("count", "count"),
                    )
                    .reset_index()
                )
                st.markdown("**Tráfico medio por zona**")
                st.bar_chart(resumen_zona.set_index("zona")["flujo_medio"])
                st.dataframe(resumen_zona, use_container_width=True, hide_index=True)
            else:
                st.dataframe(df_trafico_silver.tail(25), use_container_width=True, hide_index=True)

        with col_b:
            if not df_peatones_silver.empty and "zona" in df_peatones_silver.columns and "count" in df_peatones_silver.columns:
                resumen_peat = (
                    df_peatones_silver.groupby("zona", dropna=False)
                    .agg(
                        sensores=("sensor_id", "nunique"),
                        flujo_medio=("count", "mean"),
                    )
                    .reset_index()
                )
                st.markdown("**Flujo peatonal medio por zona**")
                st.bar_chart(resumen_peat.set_index("zona")["flujo_medio"])
                st.dataframe(resumen_peat, use_container_width=True, hide_index=True)
            else:
                st.info("Sin datos agregados de peatones disponibles.")


# ------------------------------------------------------------------------------
# PESTAÑA 2: EXPLORADOR DE SENSORES
# ------------------------------------------------------------------------------
with tab2:
    st.subheader("Explorador de Serie Temporal por Sensor")
    if df_trafico_silver.empty or "sensor_id" not in df_trafico_silver.columns:
        st.info(t["no_data"])
    else:
        sensores_disp = sorted(df_trafico_silver["sensor_id"].dropna().unique().tolist())
        sensor_sel = st.selectbox("Selecciona un sensor de tráfico", options=sensores_disp)

        df_s = df_trafico_silver[df_trafico_silver["sensor_id"] == sensor_sel].sort_values("timestamp")
        if not df_s.empty and "timestamp" in df_s.columns:
            serie_idx = df_s.set_index("timestamp")
            cols_plot = [c for c in ["count", "avg_speed_kmh"] if c in serie_idx.columns]
            if cols_plot:
                st.line_chart(serie_idx[cols_plot].tail(200))
            st.dataframe(df_s.tail(50), use_container_width=True, hide_index=True)


# ------------------------------------------------------------------------------
# PESTAÑA 3: CONTEXTO Y CUELLOS DE BOTELLA
# ------------------------------------------------------------------------------
with tab3:
    st.subheader("Contexto Urbano y Detección de Cuellos de Botella (P90 / P75)")
    if not df_ciudad_silver.empty:
        st.markdown("**Estado urbano (`hiria_garbia`)**")
        st.dataframe(df_ciudad_silver.tail(30), use_container_width=True, hide_index=True)

    if not df_trafico_silver.empty and {"sensor_id", "count", "avg_speed_kmh"}.issubset(df_trafico_silver.columns):
        stats_s = (
            df_trafico_silver.groupby("sensor_id")
            .agg(
                p75_count=("count", lambda s: s.quantile(0.75)),
                p90_speed=("avg_speed_kmh", lambda s: s.quantile(0.90)),
                ultimo_count=("count", "last"),
                ultima_speed=("avg_speed_kmh", "last"),
            )
            .reset_index()
        )
        stats_s["cuello_botella"] = (stats_s["ultimo_count"] >= stats_s["p75_count"]) & (
            stats_s["ultima_speed"] <= stats_s["p90_speed"] * 0.65
        )
        st.markdown("**Umbrales relativos por sensor**")
        st.dataframe(stats_s, use_container_width=True, hide_index=True)
    else:
        st.info("Faltan columnas `count` o `avg_speed_kmh` para calcular umbrales.")


# ------------------------------------------------------------------------------
# PESTAÑA 4: AUDITORÍA Y RECONCILIACIÓN (API vs. BRONZE vs. SILVER)
# ------------------------------------------------------------------------------
with tab4:
    st.subheader("Auditoría de Calidad (`trafikoa_warnings`) y Conteos de Capas")

    c_aud1, c_aud2 = st.columns([1, 2])
    with c_aud1:
        st.markdown("**Conteo de documentos en MongoDB**")
        df_conteos = pd.DataFrame(
            [{"coleccion": k, "documentos": v} for k, v in conteos.items()]
        )
        st.dataframe(df_conteos, use_container_width=True, hide_index=True)

    with c_aud2:
        st.markdown("**Warnings / Imputaciones registradas (`trafikoa_warnings`)**")
        if not df_warnings.empty:
            st.dataframe(df_warnings.tail(50), use_container_width=True, hide_index=True)
        else:
            st.info("No hay documentos en `trafikoa_warnings`.")

    st.divider()
    st.subheader("Reconciliación en vivo: API vs. Bronze vs. Silver")

    col_cfg1, col_cfg2, col_cfg3 = st.columns([2, 2, 1])
    with col_cfg1:
        horas_audit = st.selectbox(
            "Ventana de auditoría (horas)",
            options=[6, 12, 24, 72],
            index=2,
            key="reconcil_horas",
        )
    with col_cfg2:
        st.caption(
            "Caché activa de 30 s para no saturar la API en cada ciclo de auto-refresh."
        )
    with col_cfg3:
        if st.button("Forzar reconciliación", key="btn_reconcil_refresh", use_container_width=True):
            st.session_state.reconcil_nonce += 1
            cargar_reconciliacion_api.clear()

    resumenes_api, df_incidencias_api = cargar_reconciliacion_api(
        horas_ventana=horas_audit,
        _nonce=st.session_state.reconcil_nonce,
    )

    for res in resumenes_api:
        ds_nombre = res.get("dataset", "dataset").upper()
        st.markdown(f"**{ds_nombre}**")

        if "error" in res:
            st.warning(f"No se pudo completar la reconciliación en {ds_nombre}: {res['error']}")
            continue

        pendientes_silver = max(
            0, int(res.get("encontradas_en_bronze", 0)) - int(res.get("encontradas_en_silver", 0))
        )
        sensores_sin_alta = res.get("sensores_solo_en_api", [])

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Cobertura Colector", f"{res.get('cobertura_collector_pct', 0)} %")
        m2.metric("Pendientes Bronze → Silver", f"{pendientes_silver:,}")
        m3.metric("Exactitud Silver", f"{res.get('exactitud_silver_pct', 0)} %")
        m4.metric("Corregidos / Imputados ETL", f"{res.get('imputadas_o_corregidas_etl', 0):,}")

        st.caption(
            f"Ventana: `{res.get('ventana_inicio')}` → `{res.get('ventana_fin')}` | "
            f"API: `{res.get('filas_unicas_api', 0):,}` | "
            f"Bronze: `{res.get('encontradas_en_bronze', 0):,}` | "
            f"Silver: `{res.get('encontradas_en_silver', 0):,}` | "
            f"Sensores solo en API: `{', '.join(sensores_sin_alta) if sensores_sin_alta else 'Ninguno'}`"
        )

    if not df_incidencias_api.empty:
        st.markdown("**Registros modificados o imputados por el ETL frente a la API**")
        st.dataframe(df_incidencias_api, use_container_width=True, hide_index=True)
    else:
        st.info("No se detectaron discrepancias numéricas en la ventana reconciliada actual.")