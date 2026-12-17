from pymongo import MongoClient

# 1. Konexioa zerbitzariko MongoDB datu-basearekin
client = MongoClient("mongodb://192.168.223.11:27017")
db = client["smartcity_donostia"]

print("=" * 64)
print("   SMARTCITY DONOSTIA - DATU-BASEAREN EGOERA OSOA (GUZTIRA)")
print("=" * 64)

# 2. Bilduma guztien erregistro kopurua
print("\n--- 1. BILDUMA GUZTIAK ETA ERREGISTRO KOPURUA ---")
for col in sorted(db.list_collection_names()):
    kopurua = db[col].count_documents({})
    print(f"  * {col:<28}: {kopurua} erregistro")

# 3. Denbora-tarteak (hasiera eta amaiera)
print("\n--- 2. DENBORA-TARTEAK (HASIERA ---> AMAIERA) ---")
bilduma_denborak = ["hiria", "trafikoa", "oinezkoak", "autobusak", "bizikletak", "aparkalekuak", "eguraldia"]

for col in bilduma_denborak:
    eremua = "time" if col == "eguraldia" else "timestamp"
    min_doc = db[col].find_one(sort=[(eremua, 1)])
    max_doc = db[col].find_one(sort=[(eremua, -1)])
    hasiera = min_doc[eremua] if min_doc else "-"
    amaiera = max_doc[eremua] if max_doc else "-"
    print(f"  * {col:<15}: {hasiera}  --->  {amaiera}")

# 4. Sentsore, linea, geltoki eta aparkaleku guztien zerrenda osoa
konfigurazioa = [
    {"col": "trafikoa",     "id": "sensor_id",  "izena": "sensor_name"},
    {"col": "oinezkoak",    "id": "sensor_id",  "izena": "sensor_name"},
    {"col": "autobusak",    "id": "line_id",    "izena": "line_id"},
    {"col": "bizikletak",   "id": "station_id", "izena": "station_name"},
    {"col": "aparkalekuak", "id": "parking_id", "izena": "parking_name"},
]

for c in konfigurazioa:
    pipeline = [
        {"$group": {"_id": f"${c['id']}", "izena": {"$first": f"${c['izena']}"}, "neurketak": {"$sum": 1}}},
        {"$sort": {"neurketak": -1}},
    ]
    guztiak = list(db[c["col"]].aggregate(pipeline))
    print(f"\n--- 3. {c['col'].upper()} ({len(guztiak)} elementu desberdin) ---")
    for g in guztiak:
        print(f"  - {str(g['_id']):<18} | {str(g['izena']):<32} | {g['neurketak']} neurketa")
