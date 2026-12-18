#!/bin/bash
# Copia diaria de MongoDB y archivo de los CSV originales. Lo ejecuta el servicio "backup".
# Con "once" hace una sola copia y termina.
set -u -o pipefail
DESTINO="${DESTINO:-/backups}"
RAW="${RAW:-/bronze_raw}"
DIAS="${DIAS:-7}"
HOST="${MONGO_HOST:-mongodb}"
BASE="${DB_NAME:-smartcity_donostia}"

copiar() {
  local fecha archivo raw lista
  fecha=$(date +%Y-%m-%d_%H%M%S)
  archivo="$DESTINO/mongo_$fecha.gz"

  # Nombre provisional: una copia a medias nunca parece buena
  if mongodump --host "$HOST" --db "$BASE" --gzip --archive="$archivo.tmp" --quiet && [ -s "$archivo.tmp" ]; then
    mv "$archivo.tmp" "$archivo"
    echo "Copia correcta: $(basename "$archivo") ($(du -h "$archivo" | cut -f1))"
    # Las antiguas solo se borran si la nueva ha salido bien
    find "$DESTINO" -maxdepth 1 -name 'mongo_*.gz' -mtime +"$DIAS" -delete
  else
    rm -f "$archivo.tmp"
    echo "ERROR: la copia de MongoDB ha fallado" >&2
    return 1
  fi

  # CSV de hace más de un día: a un solo archivo comprimido
  raw="$DESTINO/raw_$fecha.tar.gz"
  lista=$(mktemp)
  find "$RAW" -type f -name '*.csv' -mmin +1440 -printf '%P\0' > "$lista"
  if [ -s "$lista" ]; then
    if tar -C "$RAW" --null -T "$lista" -czf "$raw.tmp"; then
      mv "$raw.tmp" "$raw"
      (cd "$RAW" && xargs -0 rm -f < "$lista")
      echo "CSV archivados: $(basename "$raw")"
    else
      rm -f "$raw.tmp"
      echo "ERROR: no se han podido archivar los CSV" >&2
    fi
  fi
  rm -f "$lista"
}

mkdir -p "$DESTINO"
if [ "${1:-}" = "once" ]; then
  copiar
  exit
fi
while true; do
  if copiar; then sleep 86400; else sleep 600; fi
done
