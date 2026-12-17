import os
import time
import requests
import pandas as pd
from io import StringIO
from pymongo import MongoClient, UpdateOne

# Ingurune-aldagaietatik konexio datuak hartu
URL = os.getenv("SMARTCITY_URL", "http://192.168.223.10")
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/")

# MongoDB datu-basera konektatu
bezeroa = MongoClient(MONGO_URI)
db = bezeroa["smartcity_donostia"]

# Bildumen izenak euskaraz, APIko bideak eta bikoizketak saihesteko gakoak
BILDUMAK = {
    "hiria":        ("/api/city.csv",        ["timestamp"]),
    "trafikoa": ("/api/traffic.csv", ["timestamp", "sensor_id"]),
    "oinezkoak": ("/api/pedestrians.csv", ["timestamp", "sensor_id"]),
    "autobusak":    ("/api/buses.csv",       ["timestamp", "line_id"]),
    "bizikletak":   ("/api/bikes.csv",       ["timestamp", "station_id"]),
    "aparkalekuak": ("/api/parking.csv",     ["timestamp", "parking_id"]),
    "eguraldia": ("/api/weather.csv", ["time"]),
    "ekitaldiak":   ("/api/events.csv",      ["id"])
}

def deskargatu_eta_gorde():
    for izena, (bidea, gakoak) in BILDUMAK.items():
        try:
            bilduma = db[izena]
            parametroak = {}

            # Azken deskargatutako data bilatu (deskarga inkrementala egiteko)
            if "timestamp" in gakoak:
                azkena = bilduma.find_one(sort=[("timestamp", -1)])
                if azkena and "timestamp" in azkena:
                    parametroak["from"] = azkena["timestamp"]

            # APIari datu berriak eskatu
            erantzuna = requests.get(f"{URL}{bidea}", params=parametroak, timeout=30)
            if erantzuna.status_code != 200 or not erantzuna.text.strip():
                print(f"  - {izena}: datu berririk ez edo HTTP {erantzuna.status_code}")
                continue

            # CSV testua taula bihurtu
            taula = pd.read_csv(StringIO(erantzuna.text))
            if taula.empty:
                continue

            # Errenkada bakoitzari _id bakarra jarri bikoizketak blokeatzeko
            eragiketak = []
            for errenkada in taula.to_dict(orient="records"):
                gako_balioak = [str(errenkada.get(g, "")) for g in gakoak if g in errenkada]
                doc_id = "_".join(gako_balioak) if gako_balioak else None
                if doc_id:
                    errenkada["_id"] = doc_id
                    eragiketak.append(UpdateOne({"_id": doc_id}, {"$set": errenkada}, upsert=True))

            # Datu-basean sartu (dagoeneko existitzen badira ez ditu bikoiztuko)
            if eragiketak:
                emaitza = bilduma.bulk_write(eragiketak, ordered=False)
                print(f"  - {izena}: +{emaitza.upserted_count} berri (guztira: {bilduma.count_documents({})})")

        except Exception as e:
            print(f"  - Errorea {izena} bilduman: {e}")

# Begizta infinitua: 5 minuturo (lehenetsita)
INTERVALO_SEG = int(os.getenv("COLLECTOR_INTERVALO_SEG", "300"))
while True:
    deskargatu_eta_gorde()
    print("Hurrengo deskarga laster...")
    time.sleep(INTERVALO_SEG)
