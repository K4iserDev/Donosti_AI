"""Cliente MongoDB compartido por los módulos del ETL."""
import os
from pymongo import MongoClient

MONGO_URI = os.getenv(
    "MONGO_URI",
    "mongodb://192.168.223.11:27017"
)
DB_NAME = os.getenv("DB_NAME", "smartcity_donostia")

# Un cliente por proceso. PyMongo reutiliza automáticamente sus conexiones.
client = MongoClient(
    MONGO_URI,
    serverSelectionTimeoutMS=10000,
    connectTimeoutMS=10000,
    socketTimeoutMS=60000,
    retryReads=True,
    retryWrites=True,
)

db = client[DB_NAME]
