
import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class SourceConfig:
    endpoint: str
    keys: tuple
    incremental_field: str | None = None


SMARTCITY_URL = os.getenv(
    "SMARTCITY_URL",
    "http://192.168.223.10"
).rstrip("/")

MONGO_URI = os.getenv(
    "MONGO_URI",
    "mongodb://localhost:27017/"
)

DB_NAME = os.getenv(
    "DB_NAME",
    "smartcity_donostia"
)

RAW_BACKUP_DIR = os.getenv(
    "RAW_BACKUP_DIR",
    "data/bronze_raw"
)

COLLECTOR_INTERVAL = int(
    os.getenv("COLLECTOR_INTERVALO_SEG", "300")
)

BATCH_SIZE = int(os.getenv("BATCH_SIZE", "1000"))

OVERLAP_MINUTES = int(
    os.getenv("OVERLAP_MINUTES", "10")
)

HTTP_TIMEOUT = int(os.getenv("HTTP_TIMEOUT", "60"))

MAX_RETRIES = int(os.getenv("MAX_RETRIES", "3"))

CHECK_DUPLICATES = (
    os.getenv("CHECK_DUPLICATES", "false").lower()
    in ("true", "1", "yes")
)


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
