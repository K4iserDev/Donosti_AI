
import os
import json
import hashlib
import logging
import uuid

from datetime import datetime, timezone, timedelta
from io import StringIO

import pandas as pd
import requests

from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from pymongo import MongoClient, UpdateOne
from pymongo.errors import PyMongoError

from .config import (
    SMARTCITY_URL,
    MONGO_URI,
    DB_NAME,
    RAW_BACKUP_DIR,
    BATCH_SIZE,
    OVERLAP_MINUTES,
    HTTP_TIMEOUT,
    MAX_RETRIES,
    SOURCES
)


# --------------------------------------------------
# LOGGING
# --------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

logger = logging.getLogger("DONOSTI_AI_EXTRACT")


# --------------------------------------------------
# MONGODB
# --------------------------------------------------

client = MongoClient(
    MONGO_URI,
    serverSelectionTimeoutMS=10000,
    connectTimeoutMS=10000
)

db = client[DB_NAME]

execution_collection = db["extract_executions"]


# --------------------------------------------------
# HTTP SESSION + RETRIES
# --------------------------------------------------

def create_session():

    session = requests.Session()

    retry = Retry(
        total=MAX_RETRIES,
        connect=MAX_RETRIES,
        read=MAX_RETRIES,
        status=MAX_RETRIES,
        backoff_factor=2,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
        respect_retry_after_header=True
    )

    adapter = HTTPAdapter(max_retries=retry)

    session.mount("http://", adapter)
    session.mount("https://", adapter)

    return session


session = create_session()


# --------------------------------------------------
# DATETIME UTILITIES
# --------------------------------------------------

def utc_now():

    return datetime.now(timezone.utc)


def subtract_overlap(value):

    try:

        normalized = value.replace("Z", "+00:00")

        dt = datetime.fromisoformat(normalized)

        return (
            dt - timedelta(minutes=OVERLAP_MINUTES)
        ).isoformat()

    except (ValueError, TypeError):

        logger.warning(
            "No se pudo interpretar el timestamp %s. "
            "Se utilizará el watermark original.",
            value
        )

        return value


# --------------------------------------------------
# DETERMINISTIC IDENTIFIER
# --------------------------------------------------

def generate_document_id(source, record, keys):

    values = {}

    for key in keys:

        value = record.get(key)

        if value is None or str(value).strip() == "":

            raise ValueError(
                f"Clave obligatoria vacía: {key}"
            )

        values[key] = str(value).strip()

    canonical = json.dumps(
        {
            "source": source,
            "keys": values
        },
        sort_keys=True,
        ensure_ascii=False
    )

    return hashlib.sha256(
        canonical.encode("utf-8")
    ).hexdigest()


def build_key_filter(record, keys):
    """
    Busca por clave lógica y no por _id: así se reconocen también los
    registros antiguos, que tienen otro formato de _id, y no se duplican.
    """

    key_filter = {}

    for key in keys:

        value = record[key]

        # El collector antiguo guardaba como número los ids numéricos
        if value.isdecimal() and str(int(value)) == value:
            key_filter[key] = {"$in": [value, int(value)]}
        else:
            key_filter[key] = value

    return key_filter


# --------------------------------------------------
# RAW BACKUP
# --------------------------------------------------

def save_raw_response(source, content, run_id):

    directory = os.path.join(
        RAW_BACKUP_DIR,
        source
    )

    os.makedirs(directory, exist_ok=True)

    filename = f"{run_id}.csv"

    filepath = os.path.join(
        directory,
        filename
    )

    with open(filepath, "wb") as file:

        file.write(content)

    return filepath


# --------------------------------------------------
# WATERMARK
# --------------------------------------------------


def get_watermark(source, config):

    field = config.incremental_field

    if not field:
        return None

    collection = db[source]

    query = {
        field: {
            "$exists": True,
            "$nin": ["", None]
        },
        "_source": source,
        "_run_id": {
            "$exists": True,
            "$nin": ["", None]
        },
        "_extracted_at": {
            "$exists": True,
            "$ne": None
        }
    }

    document = collection.find_one(
        query,
        sort=[(field, -1)]
    )

    # Datos del collector antiguo (sin trazabilidad): se continúa desde
    # su última fecha en vez de volver a descargar todo el histórico
    if not document:
        document = collection.find_one(
            {field: {"$exists": True, "$nin": ["", None]}},
            sort=[(field, -1)]
        )

    if not document:
        return None

    return document.get(field)





# --------------------------------------------------
# DOWNLOAD CSV
# --------------------------------------------------


def download_csv(source, config, run_id, incremental=True):

    url = SMARTCITY_URL + config.endpoint

    params = {}

    # Extracción incremental
    if incremental and config.incremental_field:

        watermark = get_watermark(source, config)

        if watermark:

            params["from"] = subtract_overlap(
                str(watermark)
            )

            logger.info(
                "%s | Watermark: %s",
                source,
                params["from"]
            )

    # Descargar CSV
    response = session.get(
        url,
        params=params,
        timeout=HTTP_TIMEOUT
    )

    response.raise_for_status()

    content = response.content

    if not content.strip():

        raise ValueError(
            f"{source}: respuesta vacía"
        )

    # Guardar respuesta original
    raw_path = save_raw_response(
        source,
        content,
        run_id
    )

    # Interpretar CSV
    try:

        df = pd.read_csv(
            StringIO(response.text),
            dtype=str,
            keep_default_na=False
        )

    except Exception as error:

        raise ValueError(
            f"{source}: error leyendo CSV: {error}"
        ) from error

    # Validar columnas obligatorias
    missing_columns = [
        key
        for key in config.keys
        if key not in df.columns
    ]

    if missing_columns:

        raise ValueError(
            f"{source}: faltan columnas: {missing_columns}"
        )

    logger.info(
        "%s | Registros descargados: %s",
        source,
        len(df)
    )

    # IMPORTANTE: devolver siempre los dos valores
    return df, raw_path


# --------------------------------------------------
# SAVE RECORDS TO BRONZE
# --------------------------------------------------

def save_records(source, df, config, run_id, raw_path):

    collection = db[source]

    received = len(df)

    valid_operations = 0
    invalid_records = 0
    inserted = 0
    modified = 0

    extracted_at = utc_now()

    # Sin este índice, cada upsert recorrería la colección entera
    collection.create_index([(key, 1) for key in config.keys])

    # Por lotes: en la primera descarga no se carga todo en memoria a la vez
    for start in range(0, received, BATCH_SIZE):

        operations = []

        batch = df.iloc[start:start + BATCH_SIZE]

        for record in batch.to_dict(orient="records"):

            try:

                document_id = generate_document_id(
                    source,
                    record,
                    config.keys
                )

                document = dict(record)

                for key in config.keys:
                    document[key] = document[key].strip()

                key_filter = build_key_filter(document, config.keys)

                document["_source"] = source
                document["_extracted_at"] = extracted_at
                document["_run_id"] = run_id
                document["_raw_file"] = raw_path
                document["_extract_version"] = "1.1"

                operations.append(
                    UpdateOne(
                        key_filter,
                        {
                            "$set": document,
                            "$setOnInsert": {"_id": document_id}
                        },
                        upsert=True
                    )
                )

                valid_operations += 1

            except (ValueError, TypeError) as error:

                invalid_records += 1

                logger.error(
                    "%s | Registro rechazado: %s",
                    source,
                    error
                )

        if not operations:
            continue

        result = collection.bulk_write(
            operations,
            ordered=False
        )

        inserted += result.upserted_count
        modified += result.modified_count

    return {
        "received": received,
        "valid": valid_operations,
        "invalid": invalid_records,
        "inserted": inserted,
        "modified": modified,
        "total": collection.count_documents({})
    }


# --------------------------------------------------
# EXECUTION AUDIT
# --------------------------------------------------

def log_execution(
    run_id,
    source,
    status,
    started_at,
    finished_at,
    metrics=None,
    error=None,
    raw_file=None
):

    execution_collection.insert_one({

        "_id": f"{run_id}_{source}",

        "run_id": run_id,

        "source": source,

        "status": status,

        "started_at": started_at,

        "finished_at": finished_at,

        "duration_seconds": (
            finished_at - started_at
        ).total_seconds(),

        "metrics": metrics or {},

        "error": str(error) if error else None,

        "raw_file": raw_file

    })


# --------------------------------------------------
# MAIN EXTRACTION FUNCTION
# --------------------------------------------------

def extract_source(source, incremental=True):

    if source not in SOURCES:

        raise ValueError(
            f"Fuente desconocida: {source}"
        )

    config = SOURCES[source]

    run_id = str(uuid.uuid4())

    started_at = utc_now()

    raw_path = None

    logger.info(
        "Iniciando extracción: %s",
        source
    )

    try:

        df, raw_path = download_csv(
            source,
            config,
            run_id,
            incremental
        )

        if df.empty:

            metrics = {
                "received": 0,
                "valid": 0,
                "invalid": 0,
                "inserted": 0,
                "modified": 0
            }

        else:

            metrics = save_records(
                source,
                df,
                config,
                run_id,
                raw_path
            )

        finished_at = utc_now()

        status = (
            "success"
            if metrics["invalid"] == 0
            else "partial"
        )

        log_execution(
            run_id,
            source,
            status,
            started_at,
            finished_at,
            metrics,
            raw_file=raw_path
        )

        logger.info(
            "%s | Estado: %s | Recibidos: %s | "
            "Nuevos: %s | Actualizados: %s | "
            "Inválidos: %s",
            source,
            status,
            metrics["received"],
            metrics["inserted"],
            metrics["modified"],
            metrics["invalid"]
        )

        return metrics

    except Exception as error:

        finished_at = utc_now()

        logger.exception(
            "%s | Error durante la extracción",
            source
        )

        try:

            log_execution(
                run_id,
                source,
                "failed",
                started_at,
                finished_at,
                error=error,
                raw_file=raw_path
            )

        except PyMongoError:

            logger.exception(
                "No se pudo guardar el registro de error"
            )

        return {
            "status": "failed",
            "error": str(error)
        }


# --------------------------------------------------
# EXTRACT ALL SOURCES
# --------------------------------------------------

def extract_all(incremental=True):

    results = {}

    for source in SOURCES:

        results[source] = extract_source(
            source,
            incremental=incremental
        )

    return results


# --------------------------------------------------
# CLOSE CONNECTIONS
# --------------------------------------------------

def close_connections():

    session.close()

    client.close()
