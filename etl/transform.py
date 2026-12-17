# etl/transform.py
import time
from pathlib import Path
import numpy as np
import pandas as pd
import yaml

KATALOGO_BIDEA = Path(__file__).resolve().parent.parent / "config" / "sensores_activos.yaml"


def kargatu_sentsore_katalogoa(bidea: Path = KATALOGO_BIDEA) -> dict:
    """40 trafiko-sentsore eta 20 oinezko-sentsore aktiboak dituen YAML katalogoa kargatzen du."""
    if not bidea.exists():
        raise FileNotFoundError(f"Ez da sentsoreen katalogoa aurkitu hemen: {bidea}")
    with open(bidea, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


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
    df["count"] = pd.to_numeric(df["count"], errors="coerce")
    df.loc[(df["count"] < 0) | (df["count"] > max_count_balioduna), "count"] = np.nan
    df["count"] = (
        df.groupby("sensor_id")["count"]
        .transform(lambda s: s.interpolate(method="linear").ffill().bfill())
        .fillna(0.0)
    )

    # 4. count == 0 eta avg_speed_kmh NaN bada, bidea libre dago (sentsorearen 90. pertzentila)
    abiadura_librea = df.groupby("sensor_id")["avg_speed_kmh"].transform(lambda s: s.quantile(0.90)).fillna(30.0)
    df["avg_speed_kmh"] = np.where(
        (df["count"] == 0) & (df["avg_speed_kmh"].isna()),
        abiadura_librea,
        df["avg_speed_kmh"],
    )
    df["avg_speed_kmh"] = df["avg_speed_kmh"].fillna(
        df.groupby("sensor_id")["avg_speed_kmh"].transform("median")
    )

    # 5. Pilaketa-indizea (ibilgailuak / abiadura)
    df["indice_congestion"] = df["count"] / (df["avg_speed_kmh"] + 1.0)

    # Añadir dentro de limpiar_trafico() en etl/transform.py
    df["vel_libre_sensor"] = df.groupby("sensor_id")["avg_speed_kmh"].transform(lambda s: s.quantile(0.90))
    df["p75_count_sensor"] = df.groupby("sensor_id")["count"].transform(lambda s: s.quantile(0.75))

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
    df["count"] = pd.to_numeric(df["count"], errors="coerce")
    df.loc[(df["count"] < 0) | (df["count"] > max_count_balioduna), "count"] = np.nan
    df["count"] = (
        df.groupby("sensor_id")["count"]
        .transform(lambda s: s.interpolate(method="linear").ffill().bfill())
        .fillna(0.0)
    )
    return df.reset_index(drop=True)


def limpiar_buses(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    df = _gehitu_denbora(df)
    df = df.sort_values(["line_id", "timestamp"]).drop_duplicates(subset=["line_id", "timestamp"])
    # Geralekuan igo ezinik geratutako bidaiariengatiko zigorra
    df["ratio_desatendidos"] = df["unserved"] / (df["passengers"] + df["waiting"] + 1.0)
    return df.reset_index(drop=True)


def limpiar_hiria(df_hiria: pd.DataFrame, df_clima: pd.DataFrame = None) -> pd.DataFrame:
    if df_hiria.empty:
        return df_hiria
    df = _gehitu_denbora(df_hiria)
    df = df.sort_values("timestamp").drop_duplicates(subset=["timestamp"])

    if df_clima is not None and not df_clima.empty:
        eguraldia = df_clima.copy()
        eguraldia["time"] = pd.to_datetime(eguraldia["time"])
        eguraldia = eguraldia.sort_values("time").drop_duplicates(subset=["time"])
        df = pd.merge_asof(
            df,
            eguraldia[["time", "rain_mm_h", "temperature_c", "condition"]],
            left_on="timestamp",
            right_on="time",
            direction="nearest",
            tolerance=pd.Timedelta("1h"),
        )
        df["llueve"] = (df["rain_mm_h"].fillna(0) > 0.1).astype(int)
    return df.reset_index(drop=True)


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
    from etl.extract import cargar_coleccion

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