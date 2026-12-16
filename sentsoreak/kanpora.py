"""
Erdigunetik kanpo dauden ilara 
handiko bidegurutzeak proposatzen ditu,
aurrez ezarritako baldintzak kontuan hartuta.
"""

import csv
import math
import pathlib

import requests

URL = "http://192.168.223.10"

if not pathlib.Path("colas.csv").exists():
    raise SystemExit("Falta colas.csv: ejecuta antes python3 -m scripts.medir")

r = requests.get(URL + "/api/state", timeout=10)
r.raise_for_status()
usados = [(s["x"], s["z"]) for s in r.json()["sensors"]]

n = 0
with open("colas.csv", encoding="utf-8") as f:
    for fila in csv.DictReader(f):
        x, z = float(fila["x"]), float(fila["z"])
        if math.hypot(x, z) < 700:  # demasiado céntrico
            continue
        if any(math.dist((x, z), p) < 300 for p in usados):  # ya cubierto
            continue
        usados.append((x, z))
        print(f"semáforo {fila['semaforo']}  x={x}  z={z}  cola media {fila['cola_media']}")
        n += 1
        if n == 8:
            break

if n == 0:
    print("No hay cruces que cumplan las condiciones.")