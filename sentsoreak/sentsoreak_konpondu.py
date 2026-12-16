import json
import math
import os
import urllib.error
import urllib.parse
import urllib.request

if os.path.exists(".env"):
    with open(".env", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

API_URL = os.getenv("SMARTCITY_API_URL", "http://192.168.223.10/api")
TOKEN = os.getenv("SMARTCITY_TOKEN", "")


def api_request(method: str, endpoint: str, payload: dict | None = None) -> tuple[int, dict | list]:
    url = f"{API_URL}{endpoint}"
    headers = {"Content-Type": "application/json"}
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"

    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read().decode("utf-8")
            return resp.status, (json.loads(body) if body else {})
    except urllib.error.HTTPError as e:
        return e.code, {"error": e.read().decode("utf-8")}
    except Exception as e:
        return 0, {"error": str(e)}


def comprobar_punto(x: float, z: float, radius: int = 80) -> int:
    query = urllib.parse.urlencode({"x": x, "z": z, "radius": radius})
    status, data = api_request("GET", f"/point?{query}")
    if status == 200 and isinstance(data, dict):
        return data.get("cars", {}).get("count", 0)
    return -1


def main():
    print("\n=== REMATE FINAL DE SENSORES ===\n")

    # 1. Reintentar renombrar S82 (con timeout ampliado a 15s)
    status, res = api_request("PATCH", "/sensors/S82", {"name": "Acceso Oeste / Ibaeta"})
    ok = 200 <= status < 300
    print(f"1. Renombrar S82 -> [{'OK' if ok else f'ERR {status}'}] {'' if ok else res}")

    # 2. Crear el sensor nº 40 usando una parada de bus con tráfico real
    _, state = api_request("GET", "/state")
    ocupados = []
    if isinstance(state, dict):
        for s in state.get("sensors", []):
            if isinstance(s, dict) and "x" in s and "z" in s:
                ocupados.append((s["x"], s["z"]))

    creado = False
    for linea in ["L5", "L9", "L13", "L16", "L17", "L25", "L28", "L1"]:
        if creado:
            break
        st, data = api_request("GET", f"/buses/{linea}")
        if st != 200 or not isinstance(data, dict):
            continue
        for stop in data.get("stops", []):
            sx, sz = round(stop.get("x", 0)), round(stop.get("z", 0))
            if any(math.hypot(sx - ox, sz - oz) < 350 for ox, oz in ocupados):
                continue
            coches = comprobar_punto(sx, sz)
            if coches >= 5:
                nombre = stop.get("name") or f"Arteria {linea} ({sx}, {sz})"
                p_st, p_res = api_request("POST", "/sensors", {"name": nombre, "x": sx, "z": sz})
                if 200 <= p_st < 300 and isinstance(p_res, dict):
                    print(f"2. Creado {p_res.get('id', '?')}: '{nombre}' ({sx}, {sz}) [{coches} coches cerca]")
                    creado = True
                    break

    # 3. Verificar total de sensores activos en la API
    _, state_final = api_request("GET", "/state")
    if isinstance(state_final, dict):
        n_traf = len(state_final.get("sensors", []))
        n_ped = len(state_final.get("pedestrianSensors", []))
        print(f"\nTotal en API ahora mismo -> Trafico: {n_traf}/40 | Peatones: {n_ped}/20\n")


if __name__ == "__main__":
    main()