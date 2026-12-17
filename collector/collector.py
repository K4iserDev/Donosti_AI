
# collector/config.py

import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


def get_int(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
        if value <= 0:
            raise ValueError
        return value
    except ValueError:
        raise ValueError(
            f"Variable de entorno {name} debe ser un entero positivo"
        )


@dataclass(frozen=True)
class SourceConfig:
    endpoint: str
    keys: tuple[str, ...]
    incremental_field: str | None = None


# API
SMARTCITY_URL = os.getenv(
    "SMARTCITY_URL",
    "http://192.168.223.10"
).rstrip("/")


# MongoDB
MONGO_URI = os.getenv(
    "MONGO_URI",
    "mongodb://localhost:27017/"
)

DB_NAME = os.getenv(
    "DB_NAME",
    "smartcity_donostia"
)


# Almacenamiento RAW
RAW_BACKUP_DIR = os.getenv(
    "RAW_BACKUP_DIR",
    "data/bronze_raw"
)


# Configuración del collector
COLLECTOR_INTERVAL = get_int(
    "COLLECTOR_INTERVALO_SEG", 300
)

BATCH_SIZE = get_int(
    "BATCH_SIZE", 1000
)

HTTP_TIMEOUT = get_int(
    "HTTP_TIMEOUT", 60
)

MAX_RETRIES = get_int(
    "MAX_RETRIES", 3
)

OVERLAP_MINUTES = get_int(
    "OVERLAP_MINUTES", 10
)


# Validaciones
CHECK_DUPLICATES = (
    os.getenv("CHECK_DUPLICATES", "false").lower()
    in ("true", "1", "yes")
)


# Fuentes de datos
SOURCES = {

    "hiria": SourceConfig(
        endpoint="/api/city.csv",
        keys=("timestamp",),
        incremental_field="timestamp"
    ),

    "trafikoa": SourceConfig(
        endpoint="/api/traffic.csv",
        keys=("timestamp", "sensor_id"),
        incremental_field="timestamp"
    ),

    "oinezkoak": SourceConfig(
        endpoint="/api/pedestrians.csv",
        keys=("timestamp", "sensor_id"),
        incremental_field="timestamp"
    ),

    "autobusak": SourceConfig(
        endpoint="/api/buses.csv",
        keys=("timestamp", "line_id"),
        incremental_field="timestamp"
    ),

    "bizikletak": SourceConfig(
        endpoint="/api/bikes.csv",
        keys=("timestamp", "station_id"),
        incremental_field="timestamp"
    ),

    "aparkalekuak": SourceConfig(
        endpoint="/api/parking.csv",
        keys=("timestamp", "parking_id"),
        incremental_field="timestamp"
    ),

    "eguraldia": SourceConfig(
        endpoint="/api/weather.csv",
        keys=("time",),
        incremental_field="time"
    ),

    "ekitaldiak": SourceConfig(
        endpoint="/api/events.csv",
        keys=("id",),
        incremental_field=None
    )
}


# Comprobación de configuración
for name, source in SOURCES.items():

    if not source.endpoint.startswith("/api/"):
        raise ValueError(
            f"Endpoint incorrecto para {name}"
        )

    if not source.keys:
        raise ValueError(
            f"La fuente {name} no tiene claves"
        )

    if source.incremental_field is not None:
        if source.incremental_field not in source.keys:
            raise ValueError(
                f"Campo incremental incorrecto en {name}"
            )
