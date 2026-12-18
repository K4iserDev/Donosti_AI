# etl/incidencias.py
"""Recalcula desde cero los rechazos y avisos de todo el histórico. No toca los datos.

Hace falta al cambiar el catálogo de sensores o las reglas de calidad: las incidencias
antiguas se guardaron con las reglas de entonces. El ETL debe estar parado.
"""
import pandas as pd

from etl.export import cargar_coleccion
from etl.kalitatea import REGLAS, auditar_calidad, auditar_calidad_peatones, auditar_calidad_trafico
from etl.load import guardar_mongo
from etl.mongo import db
from etl.transform import kargatu_sentsore_katalogoa

TRAMO = pd.Timedelta(days=14)


def recalcular(nombre: str, auditar, claves: list[str]) -> None:
    extremos = [db[nombre].find_one({"timestamp": {"$nin": [None, ""]}}, sort=[("timestamp", s)]) for s in (1, -1)]
    if not extremos[0]:
        return print(f"  {nombre}: sin datos")
    inicio, fin = (pd.Timestamp(d["timestamp"]) for d in extremos)

    tipos = [("warnings", "motivo_warning"), ("rejected", "motivo_rechazo")]
    for tipo, _ in tipos:
        db[f"{nombre}_{tipo}"].delete_many({})

    total = {"warnings": 0, "rejected": 0}
    while inicio <= fin:
        bruto = cargar_coleccion(nombre, desde_timestamp=inicio, hasta_timestamp=inicio + TRAMO)
        if not bruto.empty:
            for (tipo, motivo), df in zip(tipos, auditar(bruto)[:2]):
                if not df.empty:
                    total[tipo] += guardar_mongo(df, f"{nombre}_{tipo}", [*claves, motivo], reemplazar=False)
        inicio += TRAMO
    print(f"  {nombre}: {total['rejected']:,} rechazados, {total['warnings']:,} avisos", flush=True)


def main():
    catalogo = kargatu_sentsore_katalogoa()
    ids = {tipo: {s["id"] for s in catalogo.get(tipo, [])} for tipo in ("trafikoa", "oinezkoak")}
    recalcular("trafikoa", lambda d: auditar_calidad_trafico(d, ids["trafikoa"]), ["sensor_id", "timestamp"])
    recalcular("oinezkoak", lambda d: auditar_calidad_peatones(d, ids["oinezkoak"]), ["sensor_id", "timestamp"])
    for nombre, (claves, _) in REGLAS.items():
        recalcular(nombre, lambda d, n=nombre: auditar_calidad(d, n), claves)
    print("INCIDENCIAS RECALCULADAS")


if __name__ == "__main__":
    main()
