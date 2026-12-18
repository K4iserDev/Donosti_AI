# dashboard/app.py - Monitor en directo de Donosti_AI (todos los datasets)
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
from pymongo import MongoClient

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from evaluacion.adiskidetzea import ENDPOINTS_API, reconciliar_dataset

"""
streamlit run dashboard/app.py
"""

MONGO_URI = os.getenv("MONGO_URI", "mongodb://192.168.223.11:27017")
DB_NAME = os.getenv("DB_NAME", "smartcity_donostia")
ZONA_HORARIA = ZoneInfo(os.getenv("TZ", "Europe/Madrid") or "Europe/Madrid")

# Colecciones Bronze (lo que llega del collector) y su campo de fecha
BRONZE = {
    "trafikoa": "timestamp",
    "oinezkoak": "timestamp",
    "autobusak": "timestamp",
    "bizikletak": "timestamp",
    "aparkalekuak": "timestamp",
    "hiria": "timestamp",
    "eguraldia": "time",
    "ekitaldiak": "start",
}

st.set_page_config(page_title="Donostia en directo", page_icon="🚦", layout="wide")


@st.cache_resource
def get_db():
    db = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)[DB_NAME]
    # Índices para que las consultas por fecha sean rápidas
    for c, campo in BRONZE.items():
        db[c].create_index(campo)
        db[f"{c}_garbia"].create_index(campo)
    return db


@st.cache_data(ttl=20, show_spinner=False)
def recientes(coleccion: str, horas: int, campo: str = "timestamp") -> pd.DataFrame:
    """Registros de las últimas N horas del simulador (sirve con fechas en texto o en fecha)."""
    db = get_db()
    ultimo = db[coleccion].find_one(sort=[(campo, -1)], projection={campo: 1})
    if not ultimo or ultimo.get(campo) is None:
        return pd.DataFrame()
    fin = ultimo[campo]
    if isinstance(fin, str):
        desde = (pd.Timestamp(fin) - pd.Timedelta(hours=horas)).strftime("%Y-%m-%dT%H:%M:%S")
    else:
        desde = fin - timedelta(hours=horas)
    df = pd.DataFrame(list(db[coleccion].find({campo: {"$gt": desde}}, {"_id": 0})))
    if not df.empty:
        df[campo] = pd.to_datetime(df[campo], format="mixed", errors="coerce")
    return df


def datos(nombre: str, horas: int, campo: str = "timestamp") -> pd.DataFrame:
    """Usa la colección limpia del ETL (_garbia); si aún está vacía, la de Bronze."""
    df = recientes(f"{nombre}_garbia", horas, campo)
    return df if not df.empty else recientes(nombre, horas, campo)


def numerico(df: pd.DataFrame, columnas: list[str]) -> pd.DataFrame:
    for c in columnas:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


@st.cache_data(ttl=60, show_spinner=False)
def eventos() -> pd.DataFrame:
    db = get_db()
    df = pd.DataFrame(list(db["ekitaldiak_garbia"].find({}, {"_id": 0})))
    if df.empty:
        df = pd.DataFrame(list(db["ekitaldiak"].find({}, {"_id": 0})))
    for c in ["start", "end"]:
        if c in df.columns:
            df[c] = pd.to_datetime(df[c], format="mixed", errors="coerce")
    return numerico(df, ["attendance", "extra_demand", "duration_h"])


@st.cache_data(ttl=300, show_spinner=False)
def por_dia() -> pd.DataFrame:
    """Registros de tráfico en bruto por día del simulador, contados con el índice de fecha."""
    col = get_db()["trafikoa"]
    primero = col.find_one(sort=[("timestamp", 1)], projection={"timestamp": 1})
    ultimo = col.find_one(sort=[("timestamp", -1)], projection={"timestamp": 1})
    if not primero or not ultimo:
        return pd.DataFrame()
    dia = pd.Timestamp(str(primero["timestamp"])[:10])
    fin = pd.Timestamp(str(ultimo["timestamp"])[:10])
    filas = []
    while dia <= fin:
        siguiente = dia + pd.Timedelta(days=1)
        n = col.count_documents({"timestamp": {"$gte": dia.strftime("%Y-%m-%d"),
                                               "$lt": siguiente.strftime("%Y-%m-%d")}})
        filas.append({"_id": dia.strftime("%Y-%m-%d"), "n": n})
        dia = siguiente
    return pd.DataFrame(filas)


@st.cache_data(ttl=120, show_spinner=False)
def incidencias() -> pd.DataFrame:
    """Resumen de rechazos y avisos del ETL."""
    db = get_db()
    filas = []
    for col, campo in [(f"{c}_{tipo}", campo)
                       for c in ["trafikoa", "oinezkoak", "autobusak", "bizikletak", "aparkalekuak", "hiria"]
                       for tipo, campo in [("rejected", "motivo_rechazo"), ("warnings", "motivo_warning")]]:
        for g in db[col].aggregate([{"$group": {"_id": f"${campo}", "n": {"$sum": 1}}}]):
            filas.append({"coleccion": col, "motivo": g["_id"], "registros": g["n"]})
    return pd.DataFrame(filas)


with st.sidebar:
    eu = st.radio("Idioma / Hizkuntza", ["Español", "Euskara"]) == "Euskara"

    def t(es, eus):
        return eus if eu else es

    vivo = st.toggle(t("Actualizar solo", "Automatikoki eguneratu"), value=True)
    cada = st.slider(t("Cada (segundos)", "Maiztasuna (segundoak)"), 10, 120, 30, 10)
    horas = st.select_slider(t("Horas mostradas (simulador)", "Erakutsitako orduak"), [3, 6, 12, 24, 48], 12)


def sin_datos(que_es, que_eus):
    st.info(t(f"Aún no hay datos de {que_es}.", f"Oraindik ez dago {que_eus} daturik."))


# ---------------------------------------------------------------- pestañas
def tab_trafico():
    df = datos("trafikoa", horas)
    if df.empty:
        return sin_datos("tráfico", "trafikoko")
    df = numerico(df, ["count", "avg_speed_kmh", "indice_congestion"])
    serie = df.groupby("timestamp")[["count", "avg_speed_kmh"]].mean()
    a, b = st.columns(2)
    a.subheader(t("Vehículos por sensor", "Ibilgailuak sentsoreko"))
    a.line_chart(serie["count"])
    b.subheader(t("Velocidad media (km/h)", "Batez besteko abiadura (km/h)"))
    b.line_chart(serie["avg_speed_kmh"])

    if "zona" in df.columns:
        a, b = st.columns(2)
        a.subheader(t("Vehículos medios por zona", "Ibilgailuak auzoka"))
        a.bar_chart(df.groupby("zona")["count"].mean(), horizontal=True)
        if "indice_congestion" in df.columns:
            b.subheader(t("10 sensores más congestionados", "10 sentsore pilatuenak"))
            top = df.groupby(["sensor_id", "sensor_name", "zona"], as_index=False)[
                ["indice_congestion", "count", "avg_speed_kmh"]].mean()
            b.dataframe(top.nlargest(10, "indice_congestion").round(2), hide_index=True)
            b.caption(t("Índice de congestión: vehículos / (velocidad + 1). Más alto es peor.",
                        "Pilaketa-indizea: ibilgailuak / (abiadura + 1). Handiagoa okerragoa da."))

    if "es_cuello_botella" in df.columns:
        st.subheader(t("Cuellos de botella ahora", "Botila-lepoak orain"))
        ahora_df = df[df["timestamp"] == df["timestamp"].max()]
        cuellos = ahora_df[ahora_df["es_cuello_botella"] == True]
        if cuellos.empty:
            st.success(t("No hay ninguno en la última medición.", "Ez dago bat ere azken neurketan."))
        else:
            st.dataframe(cuellos[["sensor_id", "sensor_name", "zona", "count", "avg_speed_kmh"]], hide_index=True)

    sensor = st.selectbox(t("Ver un sensor", "Sentsore bat ikusi"), sorted(df["sensor_id"].unique()), key="sel_traf")
    s = df[df["sensor_id"] == sensor].set_index("timestamp").sort_index()
    st.line_chart(s[["count", "avg_speed_kmh"]])


def tab_peatones():
    df = datos("oinezkoak", horas)
    if df.empty:
        return sin_datos("peatones", "oinezkoen")
    df = numerico(df, ["count"])
    st.subheader(t("Peatones por sensor", "Oinezkoak sentsoreko"))
    st.line_chart(df.groupby("timestamp")["count"].mean())
    a, b = st.columns(2)
    if "zona" in df.columns:
        a.subheader(t("Media por zona", "Batez bestekoa auzoka"))
        a.bar_chart(df.groupby("zona")["count"].mean(), horizontal=True)
    b.subheader(t("Sensores con más gente", "Jende gehien duten sentsoreak"))
    nombre = "sensor_name" if "sensor_name" in df.columns else "sensor_id"
    b.bar_chart(df.groupby(nombre)["count"].mean().nlargest(10), horizontal=True)


def tab_buses():
    df = datos("autobusak", horas)
    if df.empty:
        return sin_datos("autobuses", "autobusen")
    df = numerico(df, ["passengers", "occupancy_pct", "waiting", "unserved", "full_buses",
                       "left_behind", "buses", "fleet"])
    ultimo = df[df["timestamp"] == df["timestamp"].max()]
    a, b, c, d = st.columns(4)
    a.metric(t("Pasajeros ahora", "Bidaiariak orain"), f"{ultimo['passengers'].sum():,.0f}".replace(",", "."))
    b.metric(t("Esperando en paradas", "Geralekuetan zain"), f"{ultimo['waiting'].sum():,.0f}".replace(",", "."))
    c.metric(t("Se quedaron en tierra", "Lurrean geratuak"), f"{ultimo['left_behind'].sum():,.0f}".replace(",", "."))
    d.metric(t("Buses llenos", "Autobus beteak"), f"{ultimo['full_buses'].sum():,.0f}")

    a, b = st.columns(2)
    a.subheader(t("Ocupación por línea (%)", "Okupazioa lineaka (%)"))
    a.line_chart(df.pivot_table(index="timestamp", columns="line_id", values="occupancy_pct"))
    b.subheader(t("Gente esperando por línea", "Zain dagoen jendea lineaka"))
    b.line_chart(df.pivot_table(index="timestamp", columns="line_id", values="waiting"))

    st.subheader(t("Resumen por línea", "Laburpena lineaka"))
    resumen = df.groupby("line_id").agg(
        pasajeros=("passengers", "mean"), ocupacion_pct=("occupancy_pct", "mean"),
        esperando=("waiting", "mean"), en_tierra=("left_behind", "sum"),
        sin_atender=("unserved", "sum")).round(1)
    st.dataframe(resumen)


def tab_bicis():
    df = datos("bizikletak", horas)
    if df.empty:
        return sin_datos("bicis", "bizikleten")
    df = numerico(df, ["bikes", "free_docks", "capacity", "occupancy_pct", "takes", "returns"])
    ultimo = df[df["timestamp"] == df["timestamp"].max()]
    a, b, c, d = st.columns(4)
    a.metric(t("Bicis disponibles", "Bizikleta libreak"), f"{ultimo['bikes'].sum():,.0f}".replace(",", "."))
    b.metric(t("Anclajes libres", "Ainguraketa libreak"), f"{ultimo['free_docks'].sum():,.0f}".replace(",", "."))
    c.metric(t("Estaciones vacías", "Geltoki hutsak"), int((ultimo["bikes"] == 0).sum()))
    d.metric(t("Estaciones llenas", "Geltoki beteak"), int((ultimo["free_docks"] == 0).sum()))

    a, b = st.columns(2)
    a.subheader(t("Bicis disponibles en total", "Bizikleta libreak guztira"))
    a.line_chart(df.groupby("timestamp")["bikes"].sum())
    b.subheader(t("Préstamos y devoluciones", "Maileguak eta itzulketak"))
    b.line_chart(df.groupby("timestamp")[["takes", "returns"]].sum()
                 .rename(columns={"takes": t("Préstamos", "Maileguak"), "returns": t("Devoluciones", "Itzulketak")}))

    a, b = st.columns(2)
    if "zona" in df.columns:
        a.subheader(t("Ocupación media por zona (%)", "Batez besteko okupazioa auzoka (%)"))
        a.bar_chart(ultimo.groupby("zona")["occupancy_pct"].mean(), horizontal=True)
    b.subheader(t("Estado de las estaciones ahora", "Geltokien egoera orain"))
    cols = [c for c in ["station_name", "zona", "bikes", "free_docks", "capacity", "occupancy_pct"] if c in ultimo.columns]
    b.dataframe(ultimo[cols].sort_values("occupancy_pct"), hide_index=True, height=300)

    if {"x", "z"}.issubset(ultimo.columns):
        st.subheader(t("Mapa de estaciones (coordenadas del simulador)", "Geltokien mapa (simulagailuko koordenatuak)"))
        st.scatter_chart(ultimo.assign(z=-ultimo["z"]), x="x", y="z", size="bikes", color="occupancy_pct")


def tab_parkings():
    df = datos("aparkalekuak", horas)
    if df.empty:
        return sin_datos("parkings", "aparkalekuen")
    df = numerico(df, ["capacity", "occupied", "free", "occupancy_pct"])
    ultimo = df[df["timestamp"] == df["timestamp"].max()]
    a, b, c = st.columns(3)
    a.metric(t("Plazas libres", "Plaza libreak"), f"{ultimo['free'].sum():,.0f}".replace(",", "."))
    total = ultimo["capacity"].sum()
    b.metric(t("Ocupación total", "Okupazioa guztira"), f"{ultimo['occupied'].sum() / total * 100:.1f} %" if total else "-")
    c.metric(t("Parkings llenos (≥95 %)", "Aparkaleku beteak (≥95 %)"), int((ultimo["occupancy_pct"] >= 95).sum()))

    nombre = "parking_name" if "parking_name" in df.columns else "parking_id"
    a, b = st.columns(2)
    a.subheader(t("Ocupación por parking (%)", "Okupazioa aparkalekuka (%)"))
    a.line_chart(df.pivot_table(index="timestamp", columns=nombre, values="occupancy_pct"))
    b.subheader(t("Plazas libres ahora", "Plaza libreak orain"))
    b.bar_chart(ultimo.set_index(nombre)["free"].sort_values(), horizontal=True)

    cols = [c for c in ["parking_name", "zona", "capacity", "occupied", "free", "occupancy_pct"] if c in ultimo.columns]
    st.dataframe(ultimo[cols].sort_values("occupancy_pct", ascending=False), hide_index=True)


def tab_eventos(sim_ahora):
    df = eventos()
    if df.empty:
        return sin_datos("eventos", "ekitaldien")
    a, b, c = st.columns(3)
    if "status" in df.columns:
        a.metric(t("Próximos", "Hurrengoak"), int((df["status"] == "upcoming").sum()))
        b.metric(t("En curso", "Martxan"), int(df["status"].isin(["live", "ongoing", "running"]).sum()))
    c.metric(t("Total", "Guztira"), len(df))

    if sim_ahora is not None and "start" in df.columns:
        en_curso = df[(df["start"] <= sim_ahora) & (df["end"] >= sim_ahora)]
        if not en_curso.empty:
            st.warning(t("Ahora mismo hay eventos en marcha: ", "Orain ekitaldiak martxan: ")
                       + ", ".join(en_curso["name"].astype(str)))

    a, b = st.columns(2)
    if "type" in df.columns:
        a.subheader(t("Eventos por tipo", "Ekitaldiak motaka"))
        a.bar_chart(df["type"].value_counts(), horizontal=True)
    if "venue_name" in df.columns:
        b.subheader(t("Eventos por recinto", "Ekitaldiak lekuka"))
        b.bar_chart(df["venue_name"].value_counts(), horizontal=True)

    st.subheader(t("Calendario", "Egutegia"))
    cols = [c for c in ["start", "end", "type", "name", "venue_name", "zona", "status", "attendance", "extra_demand"]
            if c in df.columns]
    st.dataframe(df[cols].sort_values("start"), hide_index=True)


def tab_ciudad():
    clima = recientes("eguraldia", horas, "time")
    if not clima.empty:
        clima = numerico(clima, ["temperature_c", "rain_mm_h"]).set_index("time").sort_index()
        a, b = st.columns(2)
        a.subheader(t("Temperatura (°C)", "Tenperatura (°C)"))
        a.line_chart(clima["temperature_c"])
        b.subheader(t("Lluvia (mm/h)", "Euria (mm/h)"))
        b.bar_chart(clima["rain_mm_h"])
        if "condition" in clima.columns:
            st.caption(t("Ahora: ", "Orain: ") + str(clima["condition"].iloc[-1]))
    else:
        sin_datos("tiempo", "eguraldiaren")

    df = datos("hiria", horas)
    if df.empty:
        return sin_datos("ciudad", "hiriaren")
    st.subheader(t("Indicadores de la ciudad", "Hiriaren adierazleak"))
    excluir = {"hora", "dia_semana", "es_finde", "llueve", "rain_mm_h", "temperature_c"}
    num = [c for c in df.columns if c not in excluir and pd.api.types.is_numeric_dtype(df[c])]
    if num:
        elegidas = st.multiselect(t("Indicadores", "Adierazleak"), num, default=num[:3], key="sel_hiria")
        if elegidas:
            st.line_chart(df.set_index("timestamp").sort_index()[elegidas])


def tab_calidad():
    st.subheader(t("Problemas detectados por el ETL", "ETLak aurkitutako arazoak"))
    filas = incidencias()
    if not filas.empty:
        st.dataframe(filas, hide_index=True)
        st.caption(t("«Sensor inactivo» significa que no está en config/sensores_activos.yaml.",
                     "«Sensor inactivo»: ez dago config/sensores_activos.yaml fitxategian."))
    else:
        st.success(t("Sin incidencias.", "Arazorik ez."))


# ---------------------------------------------------------------- panel en directo
@st.fragment(run_every=cada if vivo else None)
def panel():
    # Si una consulta falla, se enseña el error y el refresco automático sigue
    try:
        _panel()
    except Exception as exc:
        st.error(t(f"Error al leer los datos: {exc}. Se reintenta en {cada} s.",
                   f"Errorea datuak irakurtzean: {exc}. {cada} s barru berriro saiatuko da."))


def _panel():
    db = get_db()
    nombres = {
        "trafikoa": t("Tráfico", "Trafikoa"),
        "oinezkoak": t("Peatones", "Oinezkoak"),
        "autobusak": t("Buses", "Autobusak"),
        "bizikletak": t("Bicis", "Bizikletak"),
        "aparkalekuak": t("Parkings", "Aparkalekuak"),
        "hiria": t("Ciudad", "Hiria"),
        "eguraldia": t("Tiempo", "Eguraldia"),
        "ekitaldiak": t("Eventos", "Ekitaldiak"),
    }
    n = {c: db[c].estimated_document_count() for c in nombres}

    # Historial de esta sesión, para ver cómo crecen los datos
    ahora = datetime.now(ZONA_HORARIA).replace(tzinfo=None)
    hist = st.session_state.setdefault("hist_todo", [])
    if not hist or any(hist[-1].get(c) != n[c] for c in nombres):
        st.session_state.ultimo_cambio = ahora
    hist.append({"hora": ahora, **n})
    del hist[:-2000]

    for fila in (list(nombres.items())[:4], list(nombres.items())[4:]):
        for col, (c, titulo) in zip(st.columns(4), fila):
            col.metric(titulo, f"{n[c]:,}".replace(",", "."),
                       f"+{n[c] - hist[0][c]:,} ".replace(",", ".") + t("desde que abriste", "ireki zenuenetik"))

    minutos = int((ahora - st.session_state.ultimo_cambio).total_seconds() // 60)
    ultimo = db.trafikoa.find_one(sort=[("timestamp", -1)], projection={"timestamp": 1})
    sim_ahora = pd.to_datetime(ultimo["timestamp"]) if ultimo else None
    estado = t(f"Comprobado a las {ahora:%H:%M:%S}. Último cambio visto hace {minutos} min. "
               f"Hora del simulador: {sim_ahora if sim_ahora is not None else '-'}",
               f"Egiaztatua: {ahora:%H:%M:%S}. Azken aldaketa duela {minutos} min. "
               f"Simulagailuaren ordua: {sim_ahora if sim_ahora is not None else '-'}")
    if minutos >= 15:
        st.warning(estado + t(". Revisa el collector.", ". Begiratu collector-a."))
    else:
        st.caption(estado)

    pestanas = st.tabs([
        t("Crecimiento", "Hazkundea"), t("Tráfico", "Trafikoa"), t("Peatones", "Oinezkoak"),
        t("Buses", "Autobusak"), t("Bicis", "Bizikletak"), t("Parkings", "Aparkalekuak"),
        t("Eventos", "Ekitaldiak"), t("Ciudad y tiempo", "Hiria eta eguraldia"), t("Calidad", "Kalitatea")])

    with pestanas[0]:
        st.subheader(t("Registros nuevos desde que abriste", "Erregistro berriak ireki zenuenetik"))
        h = pd.DataFrame(hist).set_index("hora")
        st.line_chart((h - h.iloc[0]).rename(columns=nombres))
        dias = por_dia()
        if not dias.empty:
            st.subheader(t("Tráfico acumulado por día del simulador", "Trafiko metatua egunez egun"))
            st.area_chart(dias.set_index("_id")["n"].cumsum())

    for pestana, funcion in zip(pestanas[1:], [tab_trafico, tab_peatones, tab_buses, tab_bicis,
                                               tab_parkings, lambda: tab_eventos(sim_ahora),
                                               tab_ciudad, tab_calidad]):
        with pestana:
            try:
                funcion()
            except Exception as exc:  # un dataset raro no tumba las demás pestañas
                st.error(t(f"No se pudo dibujar esta pestaña: {exc}", f"Ezin izan da fitxa hau marraztu: {exc}"))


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