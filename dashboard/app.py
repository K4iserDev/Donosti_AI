# dashboard/app.py - Monitor en directo de Donosti_AI (todos los datasets)
# Uso: streamlit run dashboard/app.py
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

from dashboard import graficos
from dashboard.capas import ID, comparar, sin_metadatos
from dashboard.graficos import numero
from evaluacion.adiskidetzea import ENDPOINTS_API, reconciliar_dataset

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
    for c in ID:
        db[f"{c}_warnings"].create_index("timestamp")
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
    """Rechazos y avisos del ETL, contados por fuente y motivo."""
    db = get_db()
    filas = []
    for fuente in ID:
        for tipo, campo in [("rejected", "motivo_rechazo"), ("warnings", "motivo_warning")]:
            for g in db[f"{fuente}_{tipo}"].aggregate([{"$group": {"_id": f"${campo}", "n": {"$sum": 1}}}]):
                filas.append({"fuente": fuente, "tipo": tipo, "motivo": g["_id"], "registros": g["n"]})
    return pd.DataFrame(filas)


@st.cache_data(ttl=20, show_spinner=False)
def resumen_capas() -> pd.DataFrame:
    """Cuántos registros hay en cada paso."""
    db = get_db()
    filas = []
    for f in ID:
        recibidos, limpios, rechazados = (db[c].estimated_document_count() for c in (f, f"{f}_garbia", f"{f}_rejected"))
        filas.append({"fuente": f, "recibidos": recibidos, "limpios": limpios, "rechazados": rechazados,
                      "diferencia": recibidos - limpios - rechazados})
    return pd.DataFrame(filas)


@st.cache_data(ttl=300, show_spinner=False)
def sensores_rechazados() -> pd.DataFrame:
    """Sensores rechazados por no estar en el catálogo, y si aun así tienen datos limpios."""
    db = get_db()
    filas = []
    for fuente in ("trafikoa", "oinezkoak"):
        activos = set(db[f"{fuente}_garbia"].distinct("sensor_id"))
        for g in db[f"{fuente}_rejected"].aggregate([
            {"$match": {"motivo_rechazo": "INTEGRIDAD_SENSOR_INACTIVO"}},
            {"$group": {"_id": "$sensor_id", "sensor_name": {"$first": "$sensor_name"}, "registros": {"$sum": 1},
                        "desde": {"$min": "$timestamp"}, "hasta": {"$max": "$timestamp"}}},
            {"$sort": {"registros": -1}},
        ]):
            filas.append({"fuente": fuente, "sensor_id": str(g.pop("_id")), **g})
            filas[-1]["en_limpios"] = filas[-1]["sensor_id"] in activos
    return pd.DataFrame(filas)


@st.cache_data(ttl=300, show_spinner=False)
def avisos_por_dia() -> pd.DataFrame:
    """Valores corregidos por día del simulador, sumando todas las fuentes."""
    db = get_db()
    filas = []
    for fuente in ID:
        for g in db[f"{fuente}_warnings"].aggregate([{"$group": {"_id": "$timestamp", "n": {"$sum": 1}}}]):
            filas.append({"dia": str(g["_id"])[:10], "n": g["n"]})
    if not filas:
        return pd.DataFrame(columns=["dia", "n"])
    df = pd.DataFrame(filas).groupby("dia", as_index=False)["n"].sum()
    df["dia"] = pd.to_datetime(df["dia"], errors="coerce")
    return df.dropna()


@st.cache_data(ttl=20, show_spinner=False)
def tramo(fuente: str, elemento, desde: pd.Timestamp, hasta: pd.Timestamp) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Lo que llegó de la API y lo limpio, de un solo elemento y entre dos fechas."""
    db = get_db()
    filtro = {}
    if ID[fuente]:
        # El collector antiguo guardaba como número los ids numéricos
        texto = str(elemento)
        filtro[ID[fuente]] = {"$in": [texto, int(texto)] if texto.isdecimal() else [texto]}
    iso = "%Y-%m-%dT%H:%M:%S"
    crudo = db[fuente].find({**filtro, "timestamp": {"$gte": desde.strftime(iso), "$lte": hasta.strftime(iso)}}, {"_id": 0})
    limpio = db[f"{fuente}_garbia"].find(
        {**filtro, "timestamp": {"$gte": desde.to_pydatetime(), "$lte": hasta.to_pydatetime()}}, {"_id": 0})
    return tuple(sin_metadatos(pd.DataFrame(list(x))) for x in (crudo, limpio))


@st.cache_data(ttl=120, show_spinner=False)
def avisos_detalle(fuente: str, limite: int = 500) -> pd.DataFrame:
    """Valor original y valor limpio de los últimos avisos."""
    db = get_db()
    clave = ID[fuente]
    avisos = pd.DataFrame(list(db[f"{fuente}_warnings"].find({}, {"_id": 0}).sort("timestamp", -1).limit(limite)))
    if avisos.empty:
        return avisos
    fechas = pd.to_datetime(avisos["timestamp"], format="mixed", errors="coerce")
    claves = [{"timestamp": f.to_pydatetime(), **({clave: i} if clave else {})}
              for f, i in zip(fechas, avisos[clave] if clave else fechas) if pd.notna(f)]
    limpios = pd.DataFrame(list(db[f"{fuente}_garbia"].find({"$or": claves}, {"_id": 0}))) if claves else pd.DataFrame()
    orden = ["timestamp"] + ([clave] if clave else [])
    return comparar(avisos.drop_duplicates(orden), limpios, fuente)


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


def dato(columna: str) -> str:
    """Nombre legible de una columna."""
    nombres = {
        "count": t("Conteo", "Kopurua"), "avg_speed_kmh": t("Velocidad (km/h)", "Abiadura (km/h)"),
        "count_fwd": t("Conteo de ida", "Joaneko kopurua"), "count_bwd": t("Conteo de vuelta", "Itzulerako kopurua"),
        "count_walk": t("Andando", "Oinez"), "count_cross": t("Cruzando", "Gurutzatzen"), "present": t("Presentes", "Bertan"),
        "passengers": t("Pasajeros", "Bidaiariak"), "waiting": t("Esperando", "Zain"),
        "occupancy_pct": t("Ocupación (%)", "Okupazioa (%)"), "unserved": t("Sin atender", "Arreta gabe"),
        "left_behind": t("En tierra", "Lurrean"), "full_buses": t("Buses llenos", "Autobus beteak"),
        "buses": t("Buses en marcha", "Autobusak martxan"), "bikes": t("Bicis", "Bizikletak"),
        "free_docks": t("Anclajes libres", "Ainguraketa libreak"), "takes": t("Préstamos", "Maileguak"),
        "returns": t("Devoluciones", "Itzulketak"), "occupied": t("Plazas ocupadas", "Plaza beteak"),
        "free": t("Plazas libres", "Plaza libreak"), "capacity": t("Capacidad", "Edukiera"),
        "cars": t("Coches", "Autoak"), "stopped": t("Coches parados", "Auto geldiak"),
        "delay_min": t("Retraso (min)", "Atzerapena (min)"), "trips_lost": t("Viajes perdidos", "Galdutako bidaiak"),
    }
    return nombres.get(columna, columna)


# Lo primero que interesa ver de cada fuente
PRINCIPAL = {"trafikoa": "avg_speed_kmh", "oinezkoak": "count", "autobusak": "passengers",
             "bizikletak": "bikes", "aparkalekuak": "occupied", "hiria": "avg_speed_kmh"}


def tabla_cambios(cambios: pd.DataFrame):
    """Pinta la tabla «valor de la API / valor limpio»."""
    tipos = {
        "corregido": t("Valor imposible corregido", "Ezinezko balioa zuzenduta"),
        "relleno": t("Hueco rellenado", "Hutsunea beteta"),
        "quitado": t("Valor imposible quitado", "Ezinezko balioa kenduta"),
    }
    st.dataframe(
        cambios.assign(cambio=cambios["cambio"].map(tipos), columna=cambios["columna"].map(dato)), hide_index=True, height=min(320, 38 + 35 * len(cambios)),
        column_config={
            "timestamp": st.column_config.DatetimeColumn(t("Fecha", "Data"), format="DD/MM/YYYY HH:mm"),
            "id": "ID",
            "columna": t("Dato", "Datua"),
            "api": st.column_config.NumberColumn(t("Llegó de la API", "APItik iritsia"), format="%.1f"),
            "limpio": st.column_config.NumberColumn(t("Dato limpio", "Datu garbia"), format="%.1f"),
            "cambio": t("Qué ha hecho el ETL", "ETLak egindakoa"),
        })


def tab_capas(nombres):
    resumen = resumen_capas()
    resumen = resumen[resumen["recibidos"] > 0]
    if resumen.empty:
        return sin_datos("la API", "APIaren")
    filas = incidencias()
    avisos = filas[filas["tipo"] == "warnings"].groupby("fuente", as_index=False)["registros"].sum() if not filas.empty else filas

    a, b = st.columns([3, 2], gap="large")
    with a:
        st.subheader(t("¿Dónde acaban los datos que llegan?", "Non amaitzen dira iristen diren datuak?"))
        st.caption(t("Parte de lo recibido que llega a datos limpios", "Jasotakotik datu garbietara iristen den zatia"))
        st.altair_chart(graficos.destino(
            resumen.assign(fuente=resumen["fuente"].map(nombres), pendientes=resumen["diferencia"].clip(lower=0)),
            {"limpios": t("Limpios", "Garbiak"), "rechazados": t("Rechazados", "Baztertuak"),
             "pendientes": t("Pendientes", "Zain")}), key="g_destino")
    with b:
        st.subheader(t("Registros corregidos", "Zuzendutako erregistroak"))
        st.caption(t("Tenían algún valor imposible o vacío", "Ezinezko balioren bat edo hutsik zuten"))
        if avisos.empty:
            st.success(t("Ninguno.", "Bat ere ez."))
        else:
            st.altair_chart(graficos.barras(avisos.assign(fuente=avisos["fuente"].map(nombres)), "fuente", "registros",
                                            t("Corregidos", "Zuzenduak")), key="g_corregidos")
    if (resumen["diferencia"] < 0).any():
        st.warning(t("Hay rechazos antiguos que sobran. Ejecuta etl.incidencias para recalcularlos.",
                     "Bazterketa zahar batzuk soberan daude. Exekutatu etl.incidencias."))

    st.divider()
    st.subheader(t("Antes y después de la limpieza", "Garbiketaren aurretik eta ondoren"))
    directo, fallo = t("En directo", "Zuzenean"), t("Fallos corregidos", "Zuzendutako akatsak")
    f1, f2, f3, f4 = st.columns([2, 2, 3, 2])
    modo = f1.segmented_control(t("Ver", "Ikusi"), [directo, fallo], default=directo, key="capas_modo") or directo
    disponibles = resumen["fuente"].tolist()
    if modo == fallo:
        disponibles = [f for f in disponibles if not avisos.empty and f in set(avisos["fuente"])]
        if not disponibles:
            return st.success(t("No hay ningún fallo registrado.", "Ez dago akatsik erregistratuta."))
    fuente = f2.selectbox(t("Fuente", "Iturria"), disponibles, format_func=nombres.get, key=f"capas_fuente_{modo == fallo}")
    clave = ID[fuente]

    if modo == fallo:
        cambios = avisos_detalle(fuente)
        # Los huecos no llaman la atención: solo se ofrecen si no hay valores imposibles
        if not cambios.empty and (cambios["cambio"] != "relleno").any():
            cambios = cambios[cambios["cambio"] != "relleno"]
        if cambios.empty:
            return st.info(t("Los últimos avisos de esta fuente no cambiaron ningún valor.",
                             "Iturri honen azken abisuek ez zuten baliorik aldatu."))
        opciones = {(str(x.timestamp), str(x.id), x.columna): x for x in cambios.itertuples()}

        def etiqueta(k):
            x = opciones[k]
            quien = f" · {x.id}" if clave else ""
            return f"{x.timestamp:%d/%m %H:%M}{quien} · {dato(x.columna)}: {numero(x.api)} → {numero(x.limpio)}"

        elegido = f3.selectbox(t("Fallo", "Akatsa"), list(opciones), format_func=etiqueta, key=f"capas_fallo_{fuente}")
        x = opciones[elegido]
        elemento, columna = x.id, x.columna
        desde, hasta = x.timestamp - pd.Timedelta(hours=4), x.timestamp + pd.Timedelta(hours=4)
    else:
        limpio = recientes(f"{fuente}_garbia", horas)
        if limpio.empty:
            return sin_datos("esta fuente", "iturri honen")
        elemento = None
        if clave:
            nombre = clave.replace("_id", "_name")
            elementos = dict(zip(limpio[clave].astype(str), limpio[nombre] if nombre in limpio else limpio[clave]))
            elemento = f3.selectbox(t("Elemento", "Elementua"), sorted(elementos), key=f"capas_id_{fuente}",
                                    format_func=lambda i: i if str(elementos.get(i, i)) == i else f"{i} · {elementos.get(i)}")
        calculadas = {"x", "z", "hora", "dia_semana", "es_finde", "indice_congestion", "vel_libre_sensor", "p75_count_sensor",
                      "ratio_desatendidos", "lleno", "sin_bicis", "sin_huecos", "llueve", "rain_mm_h", "temperature_c"}
        medidas = [m for m in limpio.columns if m not in calculadas and pd.api.types.is_numeric_dtype(limpio[m])
                   and not pd.api.types.is_bool_dtype(limpio[m])]
        medidas.sort(key=lambda m: (m != PRINCIPAL[fuente], dato(m)))
        columna = f4.selectbox(t("Medida", "Neurria"), medidas, format_func=dato, key=f"capas_med_{fuente}")
        hasta = limpio["timestamp"].max()
        desde = hasta - pd.Timedelta(hours=horas)

    crudo, limpio = tramo(fuente, elemento, desde, hasta)
    if crudo.empty or limpio.empty or columna not in crudo or columna not in limpio:
        return sin_datos("este tramo", "tarte honen")
    junto = graficos.preparar_senal(crudo, limpio, columna)
    st.altair_chart(graficos.senal(junto, dato(columna), {
        "limpio": t("Dato limpio", "Datu garbia"), "api": t("Llega de la API", "APItik dator"),
        "imposible": t("Valor imposible", "Ezinezko balioa"), "hueco": t("Hueco rellenado", "Betetako hutsunea"),
        "igual": t("Sin cambios", "Aldaketarik gabe"), "fecha": t("Fecha", "Data"), "estado": t("Resultado", "Emaitza"),
    }), key="g_senal")
    n = junto["estado"].value_counts()
    nota = t(f"{numero(len(junto))} mediciones · Valores imposibles: {numero(n.get('imposible', 0))} · "
             f"Huecos rellenados: {numero(n.get('hueco', 0))}.",
             f"{numero(len(junto))} neurketa · Ezinezko balioak: {numero(n.get('imposible', 0))} · "
             f"Betetako hutsuneak: {numero(n.get('hueco', 0))}.")
    if columna == "avg_speed_kmh" and n.get("hueco", 0):
        nota += t(" Es normal que falte la velocidad cuando no pasa ningún coche.",
                  " Normala da abiadura falta izatea autorik pasatzen ez denean.")
    st.caption(nota)

    with st.expander(t("Ver los datos en tabla", "Ikusi datuak taulan")):
        a, b = st.columns(2)
        for lado, titulo, df in [(a, t("Tal como llega de la API", "APItik datorren bezala"), crudo),
                                 (b, t("Limpio", "Garbia"), limpio)]:
            lado.markdown(f"**{titulo}**")
            primero = ["timestamp"] + ([clave] if clave else [])
            lado.dataframe(df[primero + [k for k in df.columns if k not in primero]].sort_values("timestamp", ascending=False),
                           hide_index=True, height=320)


def tab_calidad(nombres):
    motivos = {
        "INTEGRIDAD_SENSOR_INACTIVO": t("Sensor retirado", "Kendutako sentsorea"),
        "DUPLICADO": t("Registro repetido", "Erregistro errepikatua"),
        "NULL_O_FORMATO_INVALIDO": t("Sin fecha o identificador", "Data edo identifikatzailerik gabe"),
        "RANGO_COUNT_IMPUTADO": t("Conteo imposible o vacío", "Kopuru ezinezkoa edo hutsa"),
        "RANGO_O_NAN_IMPUTADO": t("Conteo imposible o vacío", "Kopuru ezinezkoa edo hutsa"),
        "RANGO_VELOCIDAD_ANOMALA": t("Velocidad imposible", "Abiadura ezinezkoa"),
        "RANGO_SENTIDO_CORREGIDO": t("Conteo por sentido imposible", "Noranzkoko kopuru ezinezkoa"),
        "RANGO_DETALLE_CORREGIDO": t("Detalle de peatones imposible", "Oinezkoen xehetasun ezinezkoa"),
        "INCONSISTENCIA_VELOCIDAD_CERO": t("Pasan coches a 0 km/h", "Autoak 0 km/h-ra"),
    }

    def motivo(m):
        if str(m).startswith("FUERA_DE_RANGO:"):
            columnas = str(m).split(":", 1)[1].split()
            return ", ".join(dato(x) for x in columnas) + t(": imposible", ": ezinezkoa")
        return motivos.get(m, str(m))

    filas = incidencias()
    if filas.empty:
        return st.success(t("Sin incidencias.", "Arazorik ez."))
    rechazos, avisos = filas[filas["tipo"] == "rejected"], filas[filas["tipo"] == "warnings"]
    recibidos = resumen_capas()["recibidos"].sum()
    retirados = int(rechazos.loc[rechazos["motivo"] == "INTEGRIDAD_SENSOR_INACTIVO", "registros"].sum())
    errores, corregidos = int(rechazos["registros"].sum()) - retirados, int(avisos["registros"].sum())

    a, b, c = st.columns(3)
    a.metric(t("Errores rechazados", "Baztertutako akatsak"), numero(errores), border=True,
             help=t("Repetidos, sin fecha o sin identificador. No pasan a limpios.",
                    "Errepikatuak, data edo identifikatzailerik gabe. Ez dira garbietara pasatzen."))
    b.metric(t("Registros corregidos", "Zuzendutako erregistroak"), numero(corregidos), border=True,
             help=t(f"El {numero(corregidos / max(recibidos, 1) * 100, 3)} % de lo recibido. Pasan a limpios ya arreglados.",
                    f"Jasotakoaren % {numero(corregidos / max(recibidos, 1) * 100, 3)}. Konponduta pasatzen dira."))
    c.metric(t("De sensores retirados", "Kendutako sentsoreenak"), numero(retirados), border=True,
             help=t("No son errores: son sensores que se quitaron o movieron. Sus datos siguen en Bronze.",
                    "Ez dira akatsak: kendu edo mugitutako sentsoreak dira. Datuak Bronze-n daude oraindik."))

    a, b = st.columns(2, gap="large")
    with a:
        st.subheader(t("Qué se ha corregido", "Zer zuzendu den"))
        if avisos.empty:
            st.success(t("Nada.", "Ezer ez."))
        else:
            tipos = avisos.assign(motivo=avisos["fuente"].map(nombres) + " · " + avisos["motivo"].map(motivo))
            tipos = tipos.groupby("motivo", as_index=False)["registros"].sum().nlargest(10, "registros")
            st.altair_chart(graficos.barras(tipos, "motivo", "registros", t("Registros", "Erregistroak")), key="g_motivos")
    with b:
        st.subheader(t("Cuándo pasó (por semana)", "Noiz gertatu zen (asteka)"))
        dias = avisos_por_dia()
        if not dias.empty:
            st.altair_chart(graficos.columnas_semana(dias, t("Corregidos", "Zuzenduak"), t("Semana del", "Astea")), key="g_dias")

    sensores = sensores_rechazados()
    if not sensores.empty:
        activos = sensores[sensores["en_limpios"]]
        if not activos.empty:
            st.warning(t("Estos sensores salen como retirados pero están activos: ",
                         "Sentsore hauek kenduta agertzen dira, baina aktibo daude: ")
                       + ", ".join(activos["sensor_id"])
                       + t(". Son rechazos antiguos: ejecuta etl.incidencias para recalcularlos.",
                           ". Bazterketa zaharrak dira: exekutatu etl.incidencias."))
        maximo = 20
        st.subheader(t("Cuándo funcionó cada sensor retirado", "Noiz ibili zen kendutako sentsore bakoitza"))
        st.caption(t(f"{len(sensores)} sensores en total. Se muestran los {min(maximo, len(sensores))} con más registros.",
                     f"{len(sensores)} sentsore guztira. Erregistro gehien dituzten {min(maximo, len(sensores))}ak ikusten dira."))
        st.altair_chart(graficos.vida_sensores(sensores.head(maximo), {
            "nombre": t("Nombre", "Izena"), "desde": t("Primer dato", "Lehen datua"), "hasta": t("Último dato", "Azken datua"),
            "registros": t("Registros", "Erregistroak")}), key="g_sensores")

    with st.expander(t("Ver el detalle en tablas", "Ikusi xehetasuna tauletan")):
        st.dataframe(filas.assign(fuente=filas["fuente"].map(nombres), motivo=filas["motivo"].map(motivo),
                                  tipo=filas["tipo"].map({"rejected": t("Rechazado", "Baztertua"),
                                                          "warnings": t("Corregido", "Zuzendua")})), hide_index=True)
        if not sensores.empty:
            st.dataframe(sensores.assign(fuente=sensores["fuente"].map(nombres)).drop(columns="en_limpios"), hide_index=True)
        if not avisos.empty:
            fuente = st.selectbox(t("Fuente", "Iturria"), sorted(avisos["fuente"].unique()), key="cal_fuente", format_func=nombres.get)
            cambios = avisos_detalle(fuente)
            if not cambios.empty:
                tabla_cambios(cambios)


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

    limpios = {c: db[f"{c}_garbia"].estimated_document_count() for c in nombres if c != "eguraldia"}
    st.caption(t("Registros recibidos de la API y, debajo, los que han pasado a datos limpios.",
                 "APItik jasotako erregistroak eta, azpian, datu garbietara pasatu direnak."))
    for fila in (list(nombres.items())[:4], list(nombres.items())[4:]):
        for col, (c, titulo) in zip(st.columns(4), fila):
            col.metric(titulo, f"{n[c]:,}".replace(",", "."),
                       f"+{n[c] - hist[0][c]:,} ".replace(",", ".") + t("desde que abriste", "ireki zenuenetik"))
            if c in limpios:
                col.caption(f"✨ {numero(limpios[c])} " + t("limpios", "garbi"))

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
        t("Crecimiento", "Hazkundea"), t("API y limpios", "API eta garbiak"),
        t("Tráfico", "Trafikoa"), t("Peatones", "Oinezkoak"), t("Buses", "Autobusak"), t("Bicis", "Bizikletak"), t("Parkings", "Aparkalekuak"),
        t("Eventos", "Ekitaldiak"), t("Ciudad y tiempo", "Hiria eta eguraldia"), t("Calidad", "Kalitatea")])

    with pestanas[0]:
        st.subheader(t("Registros nuevos desde que abriste", "Erregistro berriak ireki zenuenetik"))
        h = pd.DataFrame(hist).set_index("hora")
        st.line_chart((h - h.iloc[0]).rename(columns=nombres))
        dias = por_dia()
        if not dias.empty:
            st.subheader(t("Tráfico acumulado por día del simulador", "Trafiko metatua egunez egun"))
            st.area_chart(dias.set_index("_id")["n"].cumsum())

    for pestana, funcion in zip(pestanas[1:], [lambda: tab_capas(nombres), tab_trafico, tab_peatones, tab_buses, tab_bicis,
                                               tab_parkings, lambda: tab_eventos(sim_ahora),
                                               tab_ciudad, lambda: tab_calidad(nombres)]):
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