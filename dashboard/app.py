# dashboard/app.py - Monitor en directo de Donosti_AI
import os
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st
from pymongo import MongoClient

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from evaluacion.adiskidetzea import ENDPOINTS_API, reconciliar_dataset

MONGO_URI = os.getenv("MONGO_URI", "mongodb://192.168.223.11:27017")
DB_NAME = os.getenv("DB_NAME", "smartcity_donostia")

st.set_page_config(page_title="Donostia en directo", page_icon="🚦", layout="wide")


@st.cache_resource
def get_db():
    db = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)[DB_NAME]
    # Índices para que las consultas por fecha sean rápidas
    for c in ["trafikoa", "trafikoa_garbia", "oinezkoak_garbia"]:
        db[c].create_index("timestamp")
    return db


@st.cache_data(ttl=20, show_spinner=False)
def recientes(coleccion: str, horas: int) -> pd.DataFrame:
    """Registros limpios de las últimas N horas del simulador."""
    db = get_db()
    ultimo = db[coleccion].find_one(sort=[("timestamp", -1)])
    if not ultimo:
        return pd.DataFrame()
    desde = ultimo["timestamp"] - timedelta(hours=horas)
    return pd.DataFrame(list(db[coleccion].find({"timestamp": {"$gt": desde}}, {"_id": 0})))


@st.cache_data(ttl=300, show_spinner=False)
def por_dia() -> pd.DataFrame:
    """Registros de tráfico en bruto por día del simulador."""
    grupos = get_db()["trafikoa"].aggregate(
        [{"$group": {"_id": {"$substr": ["$timestamp", 0, 10]}, "n": {"$sum": 1}}},
         {"$sort": {"_id": 1}}], allowDiskUse=True)
    return pd.DataFrame(list(grupos))


with st.sidebar:
    eu = st.radio("Idioma / Hizkuntza", ["Español", "Euskara"]) == "Euskara"

    def t(es, eus):
        return eus if eu else es

    vivo = st.toggle(t("Actualizar solo", "Automatikoki eguneratu"), value=True)
    cada = st.slider(t("Cada (segundos)", "Maiztasuna (segundoak)"), 10, 120, 30, 10)
    horas = st.select_slider(t("Horas mostradas (simulador)", "Erakutsitako orduak"), [3, 6, 12, 24, 48], 12)


@st.fragment(run_every=cada if vivo else None)
def panel():
    db = get_db()
    nombres = {
        "trafikoa": t("Tráfico recibido", "Jasotako trafikoa"),
        "trafikoa_garbia": t("Tráfico limpio", "Trafiko garbia"),
        "oinezkoak": t("Peatones recibidos", "Jasotako oinezkoak"),
        "oinezkoak_garbia": t("Peatones limpios", "Oinezko garbiak"),
    }
    n = {c: db[c].estimated_document_count() for c in nombres}

    # Historial de esta sesión, para ver cómo crecen los datos
    ahora = datetime.now()
    hist = st.session_state.setdefault("hist", [])
    cambio = not hist or any(hist[-1][c] != n[c] for c in nombres)
    if cambio:
        st.session_state.ultimo_cambio = ahora
    hist.append({"hora": ahora, **n})
    del hist[:-2000]

    for col, (c, titulo) in zip(st.columns(4), nombres.items()):
        col.metric(titulo, f"{n[c]:,}".replace(",", "."),
                   f"+{n[c] - hist[0][c]:,} ".replace(",", ".") + t("desde que abriste", "ireki zenuenetik"))

    minutos = int((ahora - st.session_state.ultimo_cambio).total_seconds() // 60)
    ultimo = db.trafikoa.find_one(sort=[("timestamp", -1)])
    estado = t(f"Comprobado a las {ahora:%H:%M:%S}. Último cambio visto hace {minutos} min. "
               f"Hora del simulador: {ultimo['timestamp'] if ultimo else '-'}",
               f"Egiaztatua: {ahora:%H:%M:%S}. Azken aldaketa duela {minutos} min. "
               f"Simulagailuaren ordua: {ultimo['timestamp'] if ultimo else '-'}")
    if minutos >= 15:
        st.warning(estado + t(". Revisa el collector.", ". Begiratu collector-a."))
    else:
        st.caption(estado)

    tab_crec, tab_traf, tab_peat, tab_cal = st.tabs([
        t("Crecimiento", "Hazkundea"), t("Tráfico", "Trafikoa"),
        t("Peatones", "Oinezkoak"), t("Calidad", "Kalitatea")])

    with tab_crec:
        st.subheader(t("Registros nuevos desde que abriste", "Erregistro berriak ireki zenuenetik"))
        h = pd.DataFrame(hist).set_index("hora")
        st.line_chart((h - h.iloc[0]).rename(columns=nombres))
        dias = por_dia()
        if not dias.empty:
            st.subheader(t("Tráfico acumulado por día del simulador", "Trafiko metatua egunez egun"))
            st.area_chart(dias.set_index("_id")["n"].cumsum())

    with tab_traf:
        df = recientes("trafikoa_garbia", horas)
        if df.empty:
            st.info(t("Aún no hay datos limpios. El ETL los crea cada 5 minutos.",
                      "Oraindik ez dago datu garbirik. ETLak 5 minuturo sortzen ditu."))
        else:
            serie = df.groupby("timestamp")[["count", "avg_speed_kmh"]].mean()
            a, b = st.columns(2)
            a.subheader(t("Vehículos por sensor", "Ibilgailuak sentsoreko"))
            a.line_chart(serie["count"])
            b.subheader(t("Velocidad media (km/h)", "Batez besteko abiadura (km/h)"))
            b.line_chart(serie["avg_speed_kmh"])

            a, b = st.columns(2)
            a.subheader(t("Vehículos medios por zona", "Ibilgailuak auzoka"))
            a.bar_chart(df.groupby("zona")["count"].mean(), horizontal=True)
            b.subheader(t("10 sensores más congestionados", "10 sentsore pilatuenak"))
            top = df.groupby(["sensor_id", "sensor_name", "zona"], as_index=False)[
                ["indice_congestion", "count", "avg_speed_kmh"]].mean()
            b.dataframe(top.nlargest(10, "indice_congestion").round(2), hide_index=True)
            b.caption(t("Índice de congestión: vehículos / (velocidad + 1). Más alto es peor.",
                        "Pilaketa-indizea: ibilgailuak / (abiadura + 1). Handiagoa okerragoa da."))

            st.subheader(t("Cuellos de botella ahora", "Botila-lepoak orain"))
            ahora_df = df[df["timestamp"] == df["timestamp"].max()]
            cuellos = ahora_df[ahora_df["es_cuello_botella"] == True]
            if cuellos.empty:
                st.success(t("No hay ninguno en la última medición.", "Ez dago bat ere azken neurketan."))
            else:
                st.dataframe(cuellos[["sensor_id", "sensor_name", "zona", "count", "avg_speed_kmh"]], hide_index=True)

            sensor = st.selectbox(t("Ver un sensor", "Sentsore bat ikusi"), sorted(df["sensor_id"].unique()))
            s = df[df["sensor_id"] == sensor].set_index("timestamp").sort_index()
            st.line_chart(s[["count", "avg_speed_kmh"]])

    with tab_peat:
        df = recientes("oinezkoak_garbia", horas)
        if df.empty:
            st.info(t("Aún no hay datos de peatones.", "Oraindik ez dago oinezkoen daturik."))
        else:
            st.subheader(t("Peatones por sensor", "Oinezkoak sentsoreko"))
            st.line_chart(df.groupby("timestamp")["count"].mean())
            st.subheader(t("Media por zona", "Batez bestekoa auzoka"))
            st.bar_chart(df.groupby("zona")["count"].mean(), horizontal=True)

    with tab_cal:
        st.subheader(t("Problemas detectados por el ETL", "ETLak aurkitutako arazoak"))
        filas = []
        for col, campo in [("trafikoa_rejected", "motivo_rechazo"), ("trafikoa_warnings", "motivo_warning"),
                           ("oinezkoak_rejected", "motivo_rechazo"), ("oinezkoak_warnings", "motivo_warning")]:
            for g in db[col].aggregate([{"$group": {"_id": f"${campo}", "n": {"$sum": 1}}}]):
                filas.append({"coleccion": col, "motivo": g["_id"], "registros": g["n"]})
        if filas:
            st.dataframe(pd.DataFrame(filas), hide_index=True)
            st.caption(t("«Sensor inactivo» significa que no está en config/sensores_activos.yaml.",
                         "«Sensor inactivo»: ez dago config/sensores_activos.yaml fitxategian."))
        else:
            st.success(t("Sin incidencias.", "Arazorik ez."))


st.title(t("Donostia en directo", "Donostia zuzenean"))
panel()

# Fuera del refresco automático, porque consulta la API y tarda
with st.expander(t("Comparar con la API del simulador", "Simulagailuaren APIarekin alderatu")):
    ventana = st.selectbox(t("Horas", "Orduak"), [6, 12, 24, 72], index=1)
    if st.button(t("Comparar", "Alderatu")):
        for ds, ep in ENDPOINTS_API.items():
            try:
                resumen, _ = reconciliar_dataset(ds, ep, horas_ventana=ventana)
                st.write(ds, resumen)
            except Exception as exc:
                st.warning(f"{ds}: {exc}")
