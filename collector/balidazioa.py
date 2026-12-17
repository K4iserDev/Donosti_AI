
# collector/balidazioa.py

from pymongo import MongoClient
from pymongo.errors import PyMongoError

from .config import (
    MONGO_URI,
    DB_NAME,
    SOURCES,
    CHECK_DUPLICATES
)


def count_missing(collection, field):
    """
    Cuenta campos inexistentes, nulos o vacíos.
    """

    return collection.count_documents({
        "$or": [
            {field: {"$exists": False}},
            {field: None},
            {field: ""},
            {field: {"$regex": r"^\s*$"}}
        ]
    })


def count_duplicates(collection, keys):
    """
    Detecta claves lógicas repetidas.
    """

    group_id = {
        key: f"${key}"
        for key in keys
    }

    pipeline = [
        {
            "$group": {
                "_id": group_id,
                "count": {"$sum": 1}
            }
        },
        {
            "$match": {
                "count": {"$gt": 1}
            }
        },
        {
            "$count": "duplicados"
        }
    ]

    result = list(
        collection.aggregate(
            pipeline,
            allowDiskUse=True
        )
    )

    return result[0]["duplicados"] if result else 0


def validate_source(db, source, config):

    collection = db[source]

    print("\n" + "=" * 70)
    print(f"FUENTE: {source.upper()}")
    print("=" * 70)

    total = collection.count_documents({})

    print(f"Total de documentos: {total:,}")

    if total == 0:
        print("ESTADO: SIN DATOS")
        return

    # 1. Claves obligatorias
    print("\n--- CLAVES OBLIGATORIAS ---")

    for key in config.keys:

        missing = count_missing(
            collection,
            key
        )

        print(
            f"{key}: {missing:,} incompletos"
        )

    # 2. Trazabilidad
    print("\n--- TRAZABILIDAD ---")

    metadata_fields = [
        "_source",
        "_run_id",
        "_extracted_at"
    ]

    for field in metadata_fields:

        missing = count_missing(
            collection,
            field
        )

        print(
            f"{field}: {missing:,} incompletos"
        )

    # 3. Documentos con trazabilidad completa
    complete_metadata = collection.count_documents({
        "_source": source,
        "_run_id": {
            "$exists": True,
            "$nin": [None, ""]
        },
        "_extracted_at": {
            "$exists": True,
            "$ne": None
        }
    })

    print(
        f"Documentos con trazabilidad completa: "
        f"{complete_metadata:,}"
    )

    # 4. Última extracción
    print("\n--- EXTRACCIÓN ---")

    latest = collection.find_one(
        {
            "_extracted_at": {
                "$exists": True,
                "$ne": None
            }
        },
        sort=[("_extracted_at", -1)],
        projection={
            "_extracted_at": 1,
            "_run_id": 1,
            "_source": 1
        }
    )

    if latest:

        print(
            f"Última extracción: "
            f"{latest.get('_extracted_at')}"
        )

        print(
            f"Último run_id: "
            f"{latest.get('_run_id')}"
        )

    else:

        print("No hay fechas de extracción registradas")

    # 5. Rango temporal
    field = config.incremental_field

    if field:

        print("\n--- RANGO TEMPORAL ---")

        first = collection.find_one(
            {field: {"$exists": True, "$ne": None}},
            sort=[(field, 1)],
            projection={field: 1}
        )

        last = collection.find_one(
            {field: {"$exists": True, "$ne": None}},
            sort=[(field, -1)],
            projection={field: 1}
        )

        print(
            f"Primera medición: "
            f"{first.get(field) if first else '-'}"
        )

        print(
            f"Última medición: "
            f"{last.get(field) if last else '-'}"
        )

    # 6. Duplicados lógicos
    if CHECK_DUPLICATES:

        print("\n--- DUPLICADOS LÓGICOS ---")

        duplicates = count_duplicates(
            collection,
            config.keys
        )

        print(
            f"Grupos duplicados: {duplicates:,}"
        )


def validate():

    client = MongoClient(
        MONGO_URI,
        serverSelectionTimeoutMS=10000
    )

    try:

        client.admin.command("ping")

        db = client[DB_NAME]

        print("=" * 70)
        print("DONOSTI_AI - EXTRACT VALIDATION")
        print("=" * 70)

        print(f"Base de datos: {DB_NAME}")

        total_general = 0

        for source, config in SOURCES.items():

            collection = db[source]

            total_general += collection.count_documents({})

            validate_source(
                db,
                source,
                config
            )

        print("\n" + "=" * 70)

        print(
            f"TOTAL GENERAL: {total_general:,} documentos"
        )

        print("=" * 70)

    except PyMongoError as error:

        print(f"ERROR MONGODB: {error}")
        raise

    finally:

        client.close()


if __name__ == "__main__":
    validate()
