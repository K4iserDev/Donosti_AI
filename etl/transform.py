# etl/transform.py
import time
from pathlib import Path
import numpy as np
import pandas as pd
import yaml

KATALOGO_BIDEA = Path(__file__).resolve().parent.parent / "config" / "sensores_activos.yaml"
ERREFERENTZIA_BIDEA = KATALOGO_BIDEA.with_name("referencias_trafico.yaml")


# Valores posibles por columna (mínimo, máximo). Lo normal queda muy por debajo del máximo;
# los fallos de sensor son negativos o de varios miles.
MAX_VELOCIDAD = 120.0
RANGOS_TRAFICO = {"avg_speed_kmh": (0, MAX_VELOCIDAD)}
RANGOS_PEATONES = {"present": (0, 1000)}
RANGOS_BUSES = {
    "capacity": (1, 3000), "fleet": (0, 100), "stops": (0, 200),
    "waiting": (0, 3000), "unserved": (0, 3000), "left_behind": (0, 3000),
}
RANGOS_CLIMA = {"rain_mm_h": (0, 200), "temperature_c": (-20, 50)}
# Huecos seguidos que se rellenan con el último valor válido (3 x 5 min)
MAX_RELLENO = 3


def _aplicar_rangos(df: pd.DataFrame, rangos: dict) -> pd.DataFrame:
    """Deja vacío lo que está fuera de rango. Los límites pueden ser otra columna."""
    for col, (minimo, maximo) in rangos.items():
        if col in df.columns:
            valores = pd.to_numeric(df[col], errors="coerce")
            df[col] = valores.where((valores >= minimo) & (valores <= maximo))
    return df


def _cuadrar_suma(df: pd.DataFrame, total: str, a: str, b: str, maximo: float) -> pd.DataFrame:
    """Si total = a + b y falla uno de los tres, se recupera exacto con los otros dos."""
    _aplicar_rangos(df, {c: (0, maximo) for c in (total, a, b)})
    if a in df.columns and b in df.columns:
        df[total] = df[total].fillna(df[a] + df[b])
        df[a] = df[a].fillna((df[total] - df[b]).clip(lower=0))
        df[b] = df[b].fillna((df[total] - df[a]).clip(lower=0))
    return df


def _posicion_catalogo(df: pd.DataFrame, sentsoreak: list) -> pd.DataFrame:
    """Los sensores no se mueven: la posición sale siempre del catálogo."""
    for eje in ("x", "z"):
        if eje in df.columns:
            mapa = {s["id"]: s.get(eje) for s in sentsoreak}
            df[eje] = df["sensor_id"].map(mapa).fillna(pd.to_numeric(df[eje], errors="coerce"))
    return df


def kargatu_sentsore_katalogoa(bidea: Path = KATALOGO_BIDEA) -> dict:
    """40 trafiko-sentsore eta 20 oinezko-sentsore aktiboak dituen YAML katalogoa kargatzen du."""
    if not bidea.exists():
        raise FileNotFoundError(f"Ez da sentsoreen katalogoa aurkitu hemen: {bidea}")
    with open(bidea, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def cargar_referencias(bidea: Path = ERREFERENTZIA_BIDEA) -> dict:
    """Valores normales de cada sensor, fijos (los calcula etl/referencias.py)."""
    if not bidea.exists():
        return {}
    with open(bidea, "r", encoding="utf-8") as f:
        return (yaml.safe_load(f) or {}).get("sensores", {})


def _referencia(df: pd.DataFrame, refs: dict, clave: str, columna: str, cuantil: float) -> pd.Series:
    """Referencia fija del sensor. Solo si es nuevo y no la tiene, se estima con sus datos."""
    fija = df["sensor_id"].map({s: r.get(clave) for s, r in refs.items()}).astype(float)
    return fija.fillna(df.groupby("sensor_id")[columna].transform(lambda s: s.quantile(cuantil)))


def _gehitu_denbora(df: pd.DataFrame, denbora_zutabea: str = "timestamp") -> pd.DataFrame:
    df = df.copy()
    df[denbora_zutabea] = pd.to_datetime(df[denbora_zutabea], format="mixed", errors="coerce")
    df["hora"] = df[denbora_zutabea].dt.hour
    df["dia_semana"] = df[denbora_zutabea].dt.day_of_week
    df["es_finde"] = df["dia_semana"].isin([5, 6]).astype(int)
    return df


def limpiar_trafico(df: pd.DataFrame, max_count_balioduna: float = 500.0) -> pd.DataFrame:
    if df.empty:
        return df

    katalogoa = kargatu_sentsore_katalogoa()
    trafiko_sentsoreak = katalogoa.get("trafikoa", [])
    izen_mapa = {s["id"]: s.get("izena") or s.get("nombre") or s["id"] for s in trafiko_sentsoreak}
    zona_mapa = {s["id"]: s.get("barrio") or s.get("barrio") or s.get("barrio") or s.get("zona") or s.get("auzoa") or "Ezezaguna" for s in trafiko_sentsoreak}

    # 1. 40 sentsore aktiboak bakarrik iragazi (S41, S81, S83, S85, S88... baztertzen ditu)
    if izen_mapa:
        df = df[df["sensor_id"].isin(izen_mapa.keys())].copy()

    df = _gehitu_denbora(df)
    df = df.sort_values(["sensor_id", "timestamp"]).drop_duplicates(subset=["sensor_id", "timestamp"])

    # 2. Katalogoko izen bateratuarekin eta auzoarekin (zona) aberastu
    df["sensor_name"] = df["sensor_id"].map(izen_mapa).fillna(df["sensor_name"])
    df["zona"] = df["sensor_id"].map(zona_mapa).fillna("Ezezaguna")

    # 3. Outlier-ak (adib. S58 7108 ibilgailurekin) eta balio negatiboak garbitu
    # Un sensor averiado puede mandar texto o valores imposibles: se convierten en vacío
    df = _cuadrar_suma(df, "count", "count_fwd", "count_bwd", max_count_balioduna)
    df = _aplicar_rangos(df, RANGOS_TRAFICO)
    df = _posicion_catalogo(df, trafiko_sentsoreak)
    df["count"] = (
        df.groupby("sensor_id")["count"]
        .transform(lambda s: s.ffill().bfill())  # último valor conocido, sin mirar al futuro
        .fillna(0.0)
    )
    medida = df["avg_speed_kmh"].notna()

    # 4. count == 0 eta avg_speed_kmh NaN bada, bidea libre dago (sentsorearen 90. pertzentila)
    refs = cargar_referencias()
    abiadura_librea = _referencia(df, refs, "vel_libre", "avg_speed_kmh", 0.90).fillna(30.0)
    # Última velocidad medida del sensor (aún no hay valores inventados que copiar)
    ultima = df.groupby("sensor_id")["avg_speed_kmh"].ffill(limit=MAX_RELLENO)

    df["avg_speed_kmh"] = np.select(
        [medida.to_numpy(), (df["count"] == 0).to_numpy()],
        [df["avg_speed_kmh"], abiadura_librea],
        default=ultima,
    )
    # Hueco largo sin ninguna medida reciente: mediana del sensor
    df["avg_speed_kmh"] = df["avg_speed_kmh"].fillna(
        _referencia(df, refs, "vel_mediana", "avg_speed_kmh", 0.50)
    )

    # De dónde sale cada velocidad: de la API, sin coches (vía libre) o rellenada por un fallo
    origen = np.select(
        [medida.to_numpy(), (df["count"] == 0).to_numpy()],
        ["medida", "sin_coches"],
        default="rellenada",
    )
    df["origen_velocidad"] = origen

    # 5. Pilaketa-indizea (ibilgailuak / abiadura)
    df["indice_congestion"] = df["count"] / (df["avg_speed_kmh"] + 1.0)

    # Referencias fijas: la misma medición da siempre el mismo resultado y no se usa el futuro
    df["vel_libre_sensor"] = _referencia(df, refs, "vel_libre", "avg_speed_kmh", 0.90)
    df["p75_count_sensor"] = _referencia(df, refs, "p75_count", "count", 0.75)

    cond_puntual = (
        (df["avg_speed_kmh"] < df["vel_libre_sensor"] * 0.55)
        & (df["count"] >= df["p75_count_sensor"])
        & (df["count"] > 0)
    )

    # Exigir persistencia de al menos 3 intervalos seguidos (15 minutos) por sensor
    df = df.sort_values(["sensor_id", "timestamp"])
    df["es_cuello_botella"] = (
        cond_puntual.groupby(df["sensor_id"])
        .transform(lambda s: s.rolling(3, min_periods=3).sum() == 3)
        .fillna(False)
    )
    return df.reset_index(drop=True)


def limpiar_peatones(df: pd.DataFrame, max_count_balioduna: float = 1000.0) -> pd.DataFrame:
    if df.empty:
        return df

    katalogoa = kargatu_sentsore_katalogoa()
    oinezko_sentsoreak = katalogoa.get("oinezkoak", [])
    izen_mapa = {s["id"]: s.get("izena") or s.get("nombre") or s["id"] for s in oinezko_sentsoreak}
    zona_mapa = {s["id"]: s.get("barrio") or s.get("barrio") or s.get("barrio") or s.get("zona") or s.get("auzoa") or "Ezezaguna" for s in oinezko_sentsoreak}

    # 1. Oinezkoen 20 sentsore aktiboak bakarrik iragazi
    if izen_mapa:
        df = df[df["sensor_id"].isin(izen_mapa.keys())].copy()

    df = _gehitu_denbora(df)
    df = df.sort_values(["sensor_id", "timestamp"]).drop_duplicates(subset=["sensor_id", "timestamp"])

    # 2. Katalogoko izenarekin eta zonarekin aberastu
    df["sensor_name"] = df["sensor_id"].map(izen_mapa).fillna(df["sensor_name"])
    df["zona"] = df["sensor_id"].map(zona_mapa).fillna("Ezezaguna")

    # 3. Unean uneko NaN-ak (P17, P20) egotzi eta negatiboak/outlier-ak baztertu
    df = _cuadrar_suma(df, "count", "count_walk", "count_cross", max_count_balioduna)
    df = _aplicar_rangos(df, RANGOS_PEATONES)
    df = _posicion_catalogo(df, oinezko_sentsoreak)
    df["count"] = (
        df.groupby("sensor_id")["count"]
        .transform(lambda s: s.ffill().bfill())  # último valor conocido, sin mirar al futuro
        .fillna(0.0)
    )
    return df.reset_index(drop=True)


def limpiar_buses(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    df = _gehitu_denbora(df)
    df = df.sort_values(["line_id", "timestamp"]).drop_duplicates(subset=["line_id", "timestamp"])
    df = _numericas(df, ["stops", "buses", "passengers", "capacity", "occupancy_pct",
                         "full_buses", "waiting", "left_behind", "fleet", "unserved"])
    df = _aplicar_rangos(df, RANGOS_BUSES)
    # No puede haber más pasajeros que plazas ni más buses que flota
    df = _aplicar_rangos(df, {"passengers": (0, df["capacity"]), "buses": (0, df["fleet"]),
                              "full_buses": (0, df["fleet"])})
    cols = [c for c in [*RANGOS_BUSES, "passengers", "buses", "full_buses"] if c in df.columns]
    df[cols] = df.groupby("line_id")[cols].ffill(limit=MAX_RELLENO)
    df["occupancy_pct"] = (df["passengers"] / df["capacity"] * 100).round(1)
    # Geralekuan igo ezinik geratutako bidaiariengatiko zigorra
    df["ratio_desatendidos"] = df["unserved"] / (df["passengers"] + df["waiting"] + 1.0)
    return df.reset_index(drop=True)


def limpiar_hiria(df_hiria: pd.DataFrame, df_clima: pd.DataFrame = None) -> pd.DataFrame:
    if df_hiria.empty:
        return df_hiria
    df = _gehitu_denbora(df_hiria)
    df = df.sort_values("timestamp").drop_duplicates(subset=["timestamp"])
    medidas = [c for c in df.columns if c not in ("timestamp", "weekday", "hora", "dia_semana", "es_finde")]
    df = _aplicar_rangos(df, {c: (0, MAX_VELOCIDAD if c == "avg_speed_kmh" else np.inf) for c in medidas})
    df[medidas] = df[medidas].ffill(limit=MAX_RELLENO)

    if df_clima is not None and not df_clima.empty:
        eguraldia = df_clima.copy()
        eguraldia["time"] = pd.to_datetime(eguraldia["time"], format="mixed", errors="coerce")
        eguraldia = _aplicar_rangos(eguraldia.dropna(subset=["time"]), RANGOS_CLIMA)
        eguraldia = eguraldia.sort_values("time").drop_duplicates(subset=["time"])
        df = pd.merge_asof(
            df,
            eguraldia[["time", "rain_mm_h", "temperature_c", "condition"]],
            left_on="timestamp",
            right_on="time",
            direction="nearest",
            tolerance=pd.Timedelta("1h"),
        )
        # 1 = llueve, 0 = no llueve, vacío = no hay dato del tiempo
        df["llueve"] = (df["rain_mm_h"] > 0.1).astype(float).where(df["rain_mm_h"].notna())
    return df.reset_index(drop=True)


def _zona_cercana(x: pd.Series, z: pd.Series, katalogoa: dict = None) -> pd.Series:
    """Asigna a cada punto (x, z) el barrio del sensor del catálogo más cercano."""
    katalogoa = katalogoa if katalogoa is not None else kargatu_sentsore_katalogoa()
    puntos = [
        (float(s["x"]), float(s["z"]), s.get("barrio") or s.get("zona") or "Ezezaguna")
        for tipo in ("trafikoa", "oinezkoak")
        for s in katalogoa.get(tipo, [])
        if s.get("x") is not None and s.get("z") is not None
    ]
    if not puntos or len(x) == 0:
        return pd.Series("Ezezaguna", index=x.index)
    # Se calcula solo una vez por coordenada distinta (hay pocas estaciones/parkings)
    coords = pd.DataFrame({"x": pd.to_numeric(x, errors="coerce"), "z": pd.to_numeric(z, errors="coerce")})
    unicas = coords.drop_duplicates()
    xs = unicas["x"].to_numpy(dtype=float)
    zs = unicas["z"].to_numpy(dtype=float)
    px = np.array([p[0] for p in puntos])
    pz = np.array([p[1] for p in puntos])
    barrios = np.array([p[2] for p in puntos], dtype=object)
    dist = (xs[:, None] - px[None, :]) ** 2 + (zs[:, None] - pz[None, :]) ** 2
    zona = barrios[np.nanargmin(np.where(np.isnan(dist), np.inf, dist), axis=1)]
    unicas = unicas.assign(zona=np.where(np.isnan(xs) | np.isnan(zs), "Ezezaguna", zona))
    return coords.merge(unicas, on=["x", "z"], how="left")["zona"].set_axis(x.index)


def _numericas(df: pd.DataFrame, columnas: list[str]) -> pd.DataFrame:
    for c in columnas:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def _capacidad_fiable(df: pd.DataFrame, clave: str) -> pd.DataFrame:
    """Capacidad vacía, 0 o disparatada: se usa la mediana de ese parking o estación."""
    mediana = df["capacity"].where(df["capacity"] > 0).groupby(df[clave]).transform("median")
    valida = (df["capacity"] > 0) & (df["capacity"] <= mediana * 5)
    df["capacity"] = df["capacity"].where(valida, mediana)
    return df[df["capacity"] > 0].copy()


def limpiar_parkings(df: pd.DataFrame, katalogoa: dict = None) -> pd.DataFrame:
    """Aparkalekuak: plazas fuera de rango, ocupación recalculada y zona."""
    if df.empty:
        return df
    df = _gehitu_denbora(df)
    df = df.dropna(subset=["timestamp", "parking_id"])
    df = df.sort_values(["parking_id", "timestamp"]).drop_duplicates(subset=["parking_id", "timestamp"], keep="last")
    df = _numericas(df, ["capacity", "occupied", "free", "occupancy_pct"])

    # Fuera de rango = fallo de lectura (si solo se recortara, 7.000 ocupadas parecería "lleno")
    df = _capacidad_fiable(df, "parking_id")
    df = _aplicar_rangos(df, {"occupied": (0, df["capacity"] * 1.1), "free": (0, df["capacity"])})

    # Ocupadas: si falta, capacidad - libres; siempre entre 0 y la capacidad
    df["occupied"] = df["occupied"].fillna(df["capacity"] - df["free"])
    df["occupied"] = df.groupby("parking_id")["occupied"].transform(lambda s: s.ffill().bfill())
    df["occupied"] = df["occupied"].clip(lower=0, upper=df["capacity"])
    df["free"] = df["capacity"] - df["occupied"]
    df["occupancy_pct"] = (df["occupied"] / df["capacity"] * 100).round(1)
    df["lleno"] = (df["occupancy_pct"] >= 95).astype(int)

    # Coordenadas: los ids tipo "U-76_534" llevan (x, z) dentro
    coords = df["parking_id"].astype(str).str.extract(r"(-?\d+)_(-?\d+)$")
    df["x"] = pd.to_numeric(coords[0], errors="coerce")
    df["z"] = pd.to_numeric(coords[1], errors="coerce")
    df["zona"] = _zona_cercana(df["x"], df["z"], katalogoa)
    return df.reset_index(drop=True)


def limpiar_bicis(df: pd.DataFrame, katalogoa: dict = None) -> pd.DataFrame:
    """Bizikletak: bicis/anclajes coherentes con la capacidad, estación vacía/llena y zona."""
    if df.empty:
        return df
    df = _gehitu_denbora(df)
    df = df.dropna(subset=["timestamp", "station_id"])
    df = df.sort_values(["station_id", "timestamp"]).drop_duplicates(subset=["station_id", "timestamp"], keep="last")
    df = _numericas(df, ["x", "z", "capacity", "bikes", "free_docks", "takes", "returns", "occupancy_pct"])

    df = _capacidad_fiable(df, "station_id")
    df = _aplicar_rangos(df, {"bikes": (0, df["capacity"] * 1.1), "free_docks": (0, df["capacity"]),
                              "takes": (0, 500), "returns": (0, 500)})

    df["bikes"] = df["bikes"].fillna(df["capacity"] - df["free_docks"])
    df["bikes"] = df.groupby("station_id")["bikes"].transform(lambda s: s.ffill().bfill())
    df["bikes"] = df["bikes"].clip(lower=0, upper=df["capacity"])
    df["free_docks"] = df["capacity"] - df["bikes"]
    df["occupancy_pct"] = (df["bikes"] / df["capacity"] * 100).round(1)
    for c in ["takes", "returns"]:
        df[c] = df[c].clip(lower=0).fillna(0)
    df["sin_bicis"] = (df["bikes"] == 0).astype(int)
    df["sin_huecos"] = (df["free_docks"] == 0).astype(int)
    df["zona"] = _zona_cercana(df["x"], df["z"], katalogoa)
    return df.reset_index(drop=True)


def limpiar_eventos(df: pd.DataFrame, katalogoa: dict = None) -> pd.DataFrame:
    """Ekitaldiak: fechas, duración, asistencia numérica y zona."""
    if df.empty:
        return df
    df = df.copy()
    df = df.dropna(subset=["id"]).drop_duplicates(subset=["id"], keep="last")
    df["start"] = pd.to_datetime(df["start"], format="mixed", errors="coerce")
    df["end"] = pd.to_datetime(df["end"], format="mixed", errors="coerce")
    df = df.dropna(subset=["start"])
    df = _numericas(df, ["x", "z", "duration_h", "attendance", "extra_demand"])

    # Si no hay fin, se calcula con la duración (o 2 h por defecto)
    df["duration_h"] = df["duration_h"].fillna((df["end"] - df["start"]).dt.total_seconds() / 3600).fillna(2)
    df["end"] = df["end"].fillna(df["start"] + pd.to_timedelta(df["duration_h"], unit="h"))
    df = df[df["end"] >= df["start"]].copy()

    df["hora_inicio"] = df["start"].dt.hour
    df["dia_semana"] = df["start"].dt.day_of_week
    df["es_finde"] = df["dia_semana"].isin([5, 6]).astype(int)
    df["zona"] = _zona_cercana(df["x"], df["z"], katalogoa)
    return df.sort_values("start").reset_index(drop=True)


def _formateatu_byteak(byte_kop: int) -> str:
    for unitatea in ["B", "KB", "MB", "GB"]:
        if byte_kop < 1024:
            return f"{byte_kop:.2f} {unitatea}"
        byte_kop /= 1024
    return f"{byte_kop:.2f} TB"


def inprimatu_etl_laburpena(
    df_t: pd.DataFrame,
    df_p: pd.DataFrame,
    errenkada_gordinak_t: int = None,
    errenkada_gordinak_p: int = None,
    denbora_seg: float = None,
) -> None:
    BERDEA = "\033[92m"
    HORIA = "\033[93m"
    LODIA = "\033[1m"
    BERREZARRI = "\033[0m"

    print(f"\n{LODIA}" + "=" * 68)
    print("  GARBIKETA ETA ERALDAKETA LABURPENA (ETL - SMART CITY)")
    print("=" * 68 + f"{BERREZARRI}")

    multzoak = [
        ("TRAFIKOA (Ibilgailuak)", df_t, errenkada_gordinak_t),
        ("OINEZKOAK (Oinezkoak)", df_p, errenkada_gordinak_p),
    ]

    for izena, df, gordinak in multzoak:
        sentsore_kop = df["sensor_id"].nunique()
        errenkada_kop = len(df)
        nans = int(df["count"].isna().sum())
        zonak = df["zona"].nunique()
        batezbestekoa = df["count"].mean()
        maximoa = df["count"].max()
        ram_memoria = _formateatu_byteak(df.memory_usage(deep=True).sum())

        t_has = df["timestamp"].min()
        t_buk = df["timestamp"].max()
        iraupena = t_buk - t_has
        egunak = iraupena.days
        orduak = iraupena.seconds // 3600

        egoera = f"{BERDEA}ONDO (0 NaN){BERREZARRI}" if nans == 0 else f"{HORIA}{nans} NaN{BERREZARRI}"

        print(f"\n  {LODIA}{izena}{BERREZARRI}  [{egoera}]")
        print("  " + "-" * 64)
        print(f"  • Sentsore aktiboak : {LODIA}{sentsore_kop}{BERREZARRI} ({zonak} auzo)")

        if gordinak and gordinak >= errenkada_kop:
            baztertuak = gordinak - errenkada_kop
            ehuneko_bazt = (baztertuak / gordinak) * 100
            errenkadak_txt = (
                f"{errenkada_kop:,} ({gordinak:,} gordinetik | -{baztertuak:,} baztertuta, %{ehuneko_bazt:.1f})"
            ).replace(",", ".")
        else:
            errenkadak_txt = f"{errenkada_kop:,}".replace(",", ".")

        print(f"  • Erregistro garbiak: {LODIA}{errenkadak_txt}{BERREZARRI}")
        print(f"  • RAM memoria       : {LODIA}{ram_memoria}{BERREZARRI} ({df.shape[1]} zutabe)")
        print(f"  • Denbora-tartea    : {t_has:%Y-%m-%d %H:%M} → {t_buk:%Y-%m-%d %H:%M} ({egunak}e {orduak}o)")

        abiadura_gehigarria = (
            f"  |  Batezb. abiadura: {df['avg_speed_kmh'].mean():.1f} km/h" if "avg_speed_kmh" in df.columns else ""
        )
        print(f"  • Batezb. fluxua/5m : {batezbestekoa:.1f}  |  Maximoa: {maximoa:.0f}{abiadura_gehigarria}")

    print(f"\n  {LODIA}BANAKETA AUZOKA (ZONA){BERREZARRI}")
    print("  " + "-" * 64)
    emaitza_t = df_t.groupby("zona").agg(Sentsoreak_T=("sensor_id", "nunique"), Batezb_T=("count", "mean"))
    emaitza_p = df_p.groupby("zona").agg(Sentsoreak_P=("sensor_id", "nunique"), Batezb_P=("count", "mean"))
    taula = emaitza_t.join(emaitza_p, how="outer").fillna(0)
    taula["Sentsoreak_T"] = taula["Sentsoreak_T"].astype(int)
    taula["Sentsoreak_P"] = taula["Sentsoreak_P"].astype(int)
    print(taula.to_string(float_format=lambda x: f"{x:.1f}").replace("\n", "\n  "))

    memoria_guztira = _formateatu_byteak(
        df_t.memory_usage(deep=True).sum() + df_p.memory_usage(deep=True).sum()
    )
    denbora_txt = f" ({LODIA}{denbora_seg:.2f} s{BERREZARRI}-tan)" if denbora_seg is not None else ""
    print(
        f"\n  {LODIA}PROZESATUTAKOA GUZTIRA:{BERREZARRI} {LODIA}{len(df_t) + len(df_p):,}{BERREZARRI} errenkada ({LODIA}{memoria_guztira}{BERREZARRI} RAM){denbora_txt}".replace(
            ",", "."
        )
    )
    print(f"{LODIA}{'=' * 68}{BERREZARRI}\n")


if __name__ == "__main__":
    from etl.export import cargar_coleccion

    t0 = time.perf_counter()
    gordina_t = cargar_coleccion("trafikoa")
    gordina_p = cargar_coleccion("oinezkoak")

    df_trafikoa = limpiar_trafico(gordina_t)
    df_oinezkoak = limpiar_peatones(gordina_p)
    igarotakoa = time.perf_counter() - t0

    inprimatu_etl_laburpena(
        df_trafikoa,
        df_oinezkoak,
        errenkada_gordinak_t=len(gordina_t),
        errenkada_gordinak_p=len(gordina_p),
        denbora_seg=igarotakoa,
    )