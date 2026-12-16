"""
Datuak data eta orduarekin 
izendatutako karpeta batean
gordetzen ditu CSV fitxategietan.
"""

import datetime
import pathlib

import requests

URL = "http://192.168.223.10"

carpeta = pathlib.Path("datos") / datetime.datetime.now().strftime("%Y%m%d_%H%M")
carpeta.mkdir(parents=True, exist_ok=True)

for nombre in ["traffic", "pedestrians", "city", "weather", "events"]:
    r = requests.get(f"{URL}/api/{nombre}.csv", timeout=300)
    r.raise_for_status()
    (carpeta / f"{nombre}.csv").write_bytes(r.content)
    print(nombre, len(r.text.splitlines()) - 1, "filas")

print("Guardado en", carpeta)