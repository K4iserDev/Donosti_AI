# dashboard/graficos.py
"""Gráficos de las pestañas «API y limpios» y «Calidad». Aquí no se consulta nada: solo se dibuja."""
import altair as alt
import pandas as pd
import streamlit as st

# Paleta comprobada para daltonismo, con un tono propio para cada tema
_OSCURO = {"azul": "#338ced", "naranja": "#e76624", "verde": "#00a888", "gris": "#8a8a8a", "texto": "#b5b5b5",
           "rejilla": "#33332f"}
_CLARO = {"azul": "#257de0", "naranja": "#f47230", "verde": "#00b894", "gris": "#9a9a9a", "texto": "#666666",
          "rejilla": "#e6e6e6"}


def colores() -> dict:
    tema = getattr(getattr(st, "context", None), "theme", None)
    return _CLARO if getattr(tema, "type", "dark") == "light" else _OSCURO


def numero(n, decimales: int = 0) -> str:
    """1234.5 -> 1.234,5"""
    if pd.isna(n):
        return "—"
    return f"{n:,.{decimales}f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def _acabado(grafico, alto):
    c = colores()
    return (grafico.properties(height=alto)
            .configure_view(strokeWidth=0)
            .configure_axis(gridColor=c["rejilla"], domain=False, ticks=False, labelColor=c["texto"],
                            titleColor=c["texto"], labelFontSize=12, titleFontWeight="normal", labelLimit=260)
            .configure_legend(orient="top", title=None, labelColor=c["texto"], labelFontSize=12, symbolSize=90))


def barras(df: pd.DataFrame, nombre: str, valor: str, titulo_valor: str):
    """Barras horizontales de mayor a menor, con la cifra al final de cada una."""
    c = colores()
    df = df.assign(_txt=df[valor].map(numero))
    base = alt.Chart(df).encode(
        y=alt.Y(f"{nombre}:N", sort="-x", title=None),
        x=alt.X(f"{valor}:Q", title=None, axis=None, scale=alt.Scale(domain=[0, max(float(df[valor].max()), 1) * 1.18])),
        tooltip=[alt.Tooltip(f"{nombre}:N", title=" "), alt.Tooltip("_txt:N", title=titulo_valor)])
    return _acabado(base.mark_bar(color=c["azul"], size=16, cornerRadiusEnd=4)
                    + base.mark_text(align="left", dx=6, color=c["texto"], fontSize=12).encode(text="_txt:N"),
                    34 * len(df) + 10)


def destino(df: pd.DataFrame, etiquetas: dict):
    """Qué parte de lo recibido acaba limpia, rechazada o pendiente. Una barra al 100 % por fuente."""
    c = colores()
    partes = ["limpios", "rechazados", "pendientes"]
    largo = df.melt(id_vars=["fuente", "recibidos"], value_vars=partes, var_name="parte", value_name="n")
    largo["pct"] = largo["n"] / largo["recibidos"].clip(lower=1) * 100
    largo["orden"] = largo["parte"].map(partes.index)
    largo["_n"], largo["_pct"] = largo["n"].map(numero), largo["pct"].map(lambda v: numero(v, 2) + " %")
    largo["parte"] = largo["parte"].map(etiquetas)
    orden = df["fuente"].tolist()
    y = alt.Y("fuente:N", sort=orden, title=None)
    x = alt.X("pct:Q", title=None, stack="zero", scale=alt.Scale(domain=[0, 115]),
              axis=alt.Axis(values=[0, 25, 50, 75, 100], labelExpr="datum.value + ' %'"))
    barra = alt.Chart(largo).mark_bar(size=16).encode(
        y=y, x=x, order="orden:Q",
        color=alt.Color("parte:N", scale=alt.Scale(domain=[etiquetas[p] for p in partes],
                                                   range=[c["azul"], c["naranja"], c["gris"]])),
        tooltip=[alt.Tooltip("fuente:N", title=" "), alt.Tooltip("parte:N", title="  "),
                 alt.Tooltip("_n:N", title="N"), alt.Tooltip("_pct:N", title="%")])
    fin = df.assign(pct=100.0, _txt=(df["limpios"] / df["recibidos"].clip(lower=1) * 100).map(lambda v: numero(v, 1) + " %"))
    texto = alt.Chart(fin).mark_text(align="left", dx=8, color=c["texto"], fontSize=12).encode(
        y=y, x=alt.X("pct:Q"), text="_txt:N")
    return _acabado(barra + texto, 34 * len(df) + 60)


def preparar_senal(crudo: pd.DataFrame, limpio: pd.DataFrame, columna: str) -> pd.DataFrame:
    """Une las dos versiones de una medida y clasifica cada punto."""
    partes = []
    for df, nombre in ((crudo, "api"), (limpio, "limpio")):
        df = pd.DataFrame({"timestamp": pd.to_datetime(df["timestamp"], format="mixed", errors="coerce")
                           .astype("datetime64[ns]"), nombre: pd.to_numeric(df[columna], errors="coerce")})
        partes.append(df.dropna(subset=["timestamp"]).drop_duplicates("timestamp"))
    junto = partes[0].merge(partes[1], on="timestamp", how="inner").sort_values("timestamp")
    margen = 0.2 if columna == "occupancy_pct" else 0.011
    junto["estado"] = "igual"
    junto.loc[junto["api"].isna() & junto["limpio"].notna(), "estado"] = "hueco"
    junto.loc[junto["api"].notna() & (junto["limpio"].isna() | ((junto["api"] - junto["limpio"]).abs() > margen)),
              "estado"] = "imposible"
    return junto.reset_index(drop=True)


def senal(junto: pd.DataFrame, titulo: str, txt: dict):
    """Línea limpia, puntos de la API y, pegados al borde, los valores imposibles con su cifra."""
    c = colores()
    df = junto.copy()
    normales = pd.concat([df["limpio"], df.loc[df["estado"] == "igual", "api"]]).dropna()
    bajo, alto = (float(normales.min()), float(normales.max())) if len(normales) else (0.0, 1.0)
    aire = max((alto - bajo) * 0.15, 1.0)
    piso, techo = (0.0 if bajo >= 0 else bajo - aire), alto + aire * 1.6
    # Un 7.111 aplastaría el resto del gráfico: se dibuja en el borde con su valor escrito
    df["y_api"] = df["api"].clip(piso, techo - aire * 0.6)
    df["_api"], df["_limpio"] = df["api"].map(lambda v: numero(v, 1)), df["limpio"].map(lambda v: numero(v, 1))
    df["_estado"] = df["estado"].map({"igual": txt["igual"], "hueco": txt["hueco"], "imposible": txt["imposible"]})

    escala = alt.Scale(domain=[txt["limpio"], txt["api"], txt["imposible"], txt["hueco"]],
                       range=[c["azul"], c["gris"], c["naranja"], c["verde"]])
    color = lambda nombre: alt.Color("serie:N", scale=escala)  # noqa: E731
    x = alt.X("timestamp:T", title=None, axis=alt.Axis(format="%d/%m %H:%M", grid=False, tickCount=7, labelOverlap=True))
    y = lambda col: alt.Y(f"{col}:Q", title=titulo, scale=alt.Scale(domain=[piso, techo], nice=False))  # noqa: E731

    def capa(datos, nombre):
        return alt.Chart(datos.assign(serie=nombre))

    linea = capa(df, txt["limpio"]).mark_line(strokeWidth=2).encode(x=x, y=y("limpio"), color=color(0))
    api = capa(df[df["estado"] == "igual"], txt["api"]).mark_circle(size=26, opacity=0.9).encode(x=x, y=y("y_api"), color=color(0))
    huecos = capa(df[df["estado"] == "hueco"], txt["hueco"]).mark_circle(size=34, opacity=1).encode(
        x=x, y=y("limpio"), color=color(0))
    malos = capa(df[df["estado"] == "imposible"], txt["imposible"])
    marca = malos.mark_point(size=130, filled=True, opacity=1, shape="diamond").encode(x=x, y=y("y_api"), color=color(0))
    cifra = malos.mark_text(dy=-15, fontSize=13, fontWeight="bold", color=c["texto"]).encode(x=x, y=y("y_api"), text="_api:N")

    cerca = alt.selection_point(nearest=True, on="pointermove", fields=["timestamp"], empty=False, clear="pointerout")
    guia = alt.Chart(df).mark_rule(color=c["texto"], strokeWidth=1).encode(
        x=x, opacity=alt.condition(cerca, alt.value(0.6), alt.value(0)),
        tooltip=[alt.Tooltip("timestamp:T", title=txt["fecha"], format="%d/%m/%Y %H:%M"),
                 alt.Tooltip("_api:N", title=txt["api"]), alt.Tooltip("_limpio:N", title=txt["limpio"]),
                 alt.Tooltip("_estado:N", title=txt["estado"])]).add_params(cerca)
    return _acabado(linea + api + huecos + marca + cifra + guia, 360)


def columnas_semana(df: pd.DataFrame, titulo: str, semana: str):
    """Total por semana. Se incluyen las semanas a cero para que se vean los periodos sin fallos."""
    c = colores()
    lunes = df["dia"] - pd.to_timedelta(df["dia"].dt.dayofweek, unit="D")
    df = df.groupby(lunes)["n"].sum().asfreq("7D", fill_value=0).rename_axis("dia").reset_index()
    df["_dia"] = df["dia"].dt.strftime("%d/%m")
    return _acabado(alt.Chart(df.assign(_n=df["n"].map(numero))).mark_bar(
        color=c["azul"], cornerRadiusEnd=3, width={"band": 0.75}).encode(
        x=alt.X("_dia:O", sort=None, title=None, axis=alt.Axis(grid=False, labelAngle=0, labelOverlap=True)),
        y=alt.Y("n:Q", title=None, axis=alt.Axis(tickMinStep=1, tickCount=4)),
        tooltip=[alt.Tooltip("_dia:N", title=semana), alt.Tooltip("_n:N", title=titulo)]), 240)


def vida_sensores(df: pd.DataFrame, txt: dict):
    """Una barra por sensor retirado, desde su primer dato hasta el último."""
    c = colores()
    df = df.assign(desde=pd.to_datetime(df["desde"], format="mixed"), hasta=pd.to_datetime(df["hasta"], format="mixed"),
                   _n=df["registros"].map(numero))
    return _acabado(alt.Chart(df).mark_bar(color=c["azul"], size=9, cornerRadius=4).encode(
        y=alt.Y("sensor_id:N", sort=alt.EncodingSortField("desde"), title=None),
        x=alt.X("desde:T", title=None, axis=alt.Axis(format="%d/%m", tickCount=8)), x2="hasta:T",
        tooltip=[alt.Tooltip("sensor_id:N", title="ID"), alt.Tooltip("sensor_name:N", title=txt["nombre"]),
                 alt.Tooltip("desde:T", title=txt["desde"], format="%d/%m/%Y %H:%M"),
                 alt.Tooltip("hasta:T", title=txt["hasta"], format="%d/%m/%Y %H:%M"),
                 alt.Tooltip("_n:N", title=txt["registros"])]), alt.Step(20))
