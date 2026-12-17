
import logging

from .common import (
    extract_source,
    close_connections
)

from .config import SOURCES

 
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

logger = logging.getLogger("DONOSTI_AI_BACKFILL")


def main():

    logger.info("=" * 60)
    logger.info("DONOSTI_AI - HISTORICAL BACKFILL")
    logger.info("=" * 60)

    results = {}

    try:

        for source in SOURCES:

            logger.info(
                "Recuperando histórico: %s",
                source
            )

            result = extract_source(
                source,
                incremental=False
            )

            results[source] = result

        logger.info("=" * 60)
        logger.info("RESUMEN DEL BACKFILL")
        logger.info("=" * 60)

        for source, result in results.items():

            logger.info(
                "%s: %s",
                source,
                result
            )

    finally:

        close_connections()


if __name__ == "__main__":

    main()
