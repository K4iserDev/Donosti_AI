# etl/pipeline.py
"""Ejecuta el ETL en bucle, sin intervención manual."""
import logging
import os
import time

from etl.load import ejecutar_etl

INTERVALO_SEG = int(os.getenv("ETL_INTERVALO_SEG", "300"))


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    while True:
        try:
            if ejecutar_etl(incremental=True, guardar_en_mongo=True):
                continue  # había datos pendientes: sigue sin esperar hasta ponerse al día
        except Exception:
            # Un fallo puntual (Mongo caído, dato raro) no detiene el proceso
            logging.exception("El ETL ha fallado; se reintenta en %s s", INTERVALO_SEG)
        time.sleep(INTERVALO_SEG)


if __name__ == "__main__":
    main()
