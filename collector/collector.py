# collector/collector.py
"""Descarga datos nuevos de la API cada cierto tiempo, sin intervención manual."""

import signal
import threading
import time

from .common import close_connections, extract_all, logger
from .config import COLLECTOR_INTERVAL

# Se activa con "docker stop" o Ctrl+C para terminar sin cortar una escritura
stop = threading.Event()


def main():

    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    logger.info("Collector en marcha (cada %s s)", COLLECTOR_INTERVAL)

    try:

        while not stop.is_set():

            start = time.monotonic()

            # Un fallo en una fuente no detiene las demás (lo gestiona extract_source)
            results = extract_all(incremental=True)

            failed = [s for s, r in results.items() if r.get("status") == "failed"]

            if failed:
                logger.error("Fuentes con error en este ciclo: %s", ", ".join(failed))

            # Se descuenta lo que ha tardado la descarga para mantener el ritmo
            stop.wait(max(1, COLLECTOR_INTERVAL - (time.monotonic() - start)))

    finally:

        logger.info("Collector detenido")
        close_connections()


if __name__ == "__main__":
    main()
