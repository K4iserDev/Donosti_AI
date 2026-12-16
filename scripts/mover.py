import os, requests

URL = "http://192.168.223.10"
TOKEN = os.getenv("SMARTCITY_TOKEN", "")
H = {"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}

QUITAR = ["S33", "S40", "S42", "S61", "S70"]
NUEVOS = [(564.8, 1709.9), (-2007.0, 1554.5), (1211.7, -428.5),
          (2602.8, -333.2), (1730.0, -380.8)]

if input("¿Mover 5 sensores fuera del centro? (s/n) ") != "s":
    raise SystemExit("Cancelado.")

actuales = {s["id"] for s in requests.get(URL + "/api/state", timeout=10).json()["sensors"]}
for i in QUITAR:
    if i in actuales:
        requests.delete(f"{URL}/api/sensors/{i}", headers=H, timeout=30).raise_for_status()
        print("Borrado", i)

for n, (x, z) in enumerate(NUEVOS, 1):
    r = requests.post(URL + "/api/sensors", headers=H, timeout=30,
                      json={"x": x, "z": z, "name": f"Fuera {n}"})
    r.raise_for_status()
    print("Creado", r.json()["id"], n)