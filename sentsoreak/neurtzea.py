"""
Semaforoen batez besteko ilarak 
neurtzen ditu eta emaitzak CSV fitxategi
batean gordetzen ditu.
"""

import csv
import time

import requests

URL = "http://192.168.223.10"


def sumar(v):
    """Suma todos los números que haya dentro de v."""
    if isinstance(v, dict):
        return sum(sumar(x) for x in v.values())
    return v if isinstance(v, (int, float)) else 0


def cola(d):
    """Suma los coches parados de un semáforo."""
    if not isinstance(d, dict):
        return 0
    return sum(sumar(v) if k == "queue" else cola(v) for k, v in d.items())

total, veces, pos = {}, {}, {}

for n in range(1, 57):
    try:
        r = requests.get(URL + "/api/signals", timeout=10)
        r.raise_for_status()
        datos = r.json()
    except requests.RequestException as e:
        print(f"Lectura {n}/56: error de conexión ({e})", flush=True)
        time.sleep(30)
        continue

    for s in datos if isinstance(datos, list) else datos["signals"]:
        i = s["id"]
        total[i] = total.get(i, 0) + cola(s)
        veces[i] = veces.get(i, 0) + 1
        pos[i] = (s["x"], s["z"])

    with open("colas.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["semaforo", "x", "z", "cola_media"])
        for i in sorted(total, key=lambda k: total[k] / veces[k], reverse=True):
            w.writerow([i, *pos[i], round(total[i] / veces[i], 2)])

    print(f"Lectura {n}/56", flush=True)
    time.sleep(30)

print("Terminado. Resultado en colas.csv")