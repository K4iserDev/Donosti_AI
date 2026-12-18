# dashboard/capas.py
"""Compara lo que llega de la API (Bronze) con lo que deja el ETL (Silver)."""
import pandas as pd

# Columna que identifica cada elemento en cada fuente
ID = {
    "trafikoa": "sensor_id",
    "oinezkoak": "sensor_id",
    "autobusak": "line_id",
    "bizikletak": "station_id",
    "aparkalekuak": "parking_id",
    "hiria": None,
}
# Se calculan con otras columnas y difieren en el redondeo
TOLERANCIA = {"occupancy_pct": 0.2}
NO_COMPARAR = {"x", "z", "timestamp", "weekday"}


def sin_metadatos(df: pd.DataFrame) -> pd.DataFrame:
    return df[[c for c in df.columns if not c.startswith("_")]]


def comparar(crudo: pd.DataFrame, limpio: pd.DataFrame, fuente: str) -> pd.DataFrame:
    """Una fila por cada valor que el ETL ha cambiado: fecha, id, columna, api, limpio y cambio."""
    columnas = ["timestamp", "id", "columna", "api", "limpio", "cambio"]
    if crudo.empty or limpio.empty:
        return pd.DataFrame(columns=columnas)
    clave = ID[fuente]
    claves = ["timestamp"] + ([clave] if clave else [])
    crudo, limpio = crudo.copy(), limpio.copy()
    for df in (crudo, limpio):
        df["timestamp"] = pd.to_datetime(df["timestamp"], format="mixed", errors="coerce").astype("datetime64[ns]")

    comunes = [c for c in crudo.columns if c in limpio.columns and c not in claves and c not in NO_COMPARAR
               and not c.endswith(("_id", "_name")) and pd.api.types.is_numeric_dtype(limpio[c])]
    junto = crudo[claves + comunes].merge(limpio[claves + comunes], on=claves, suffixes=("_api", "_limpio"))

    partes = []
    for c in comunes:
        api = pd.to_numeric(junto[f"{c}_api"], errors="coerce")
        lim = pd.to_numeric(junto[f"{c}_limpio"], errors="coerce")
        relleno = api.isna() & lim.notna()
        quitado = api.notna() & lim.isna()
        corregido = (api - lim).abs() > TOLERANCIA.get(c, 0.011)
        cambia = relleno | quitado | corregido
        if not cambia.any():
            continue
        cambio = pd.Series("corregido", index=junto.index).mask(relleno, "relleno").mask(quitado, "quitado")
        partes.append(pd.DataFrame({
            "timestamp": junto["timestamp"], "id": junto[clave] if clave else "-",
            "columna": c, "api": api, "limpio": lim, "cambio": cambio,
        })[cambia])
    if not partes:
        return pd.DataFrame(columns=columnas)
    return pd.concat(partes).sort_values("timestamp", ascending=False).reset_index(drop=True)
