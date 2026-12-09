"""Caduca exclusivamente una sesión en la base desechable del ensayo nativo."""
from datetime import datetime, timezone
import re
import sys

from pymongo import MongoClient

base, usuario = sys.argv[1:]
if not re.fullmatch(r"el_asador_test_[0-9a-f]{12}_identity", base) or not re.fullmatch(r"[0-9a-f]{24}", usuario):
    raise SystemExit("Identificadores de la prueba no válidos")
with MongoClient("mongodb://127.0.0.1:27017", serverSelectionTimeoutMS=3500) as mongo:
    resultado = mongo[base].sesiones.update_many(
        {"user_id": usuario}, {"$set": {"expires_at": datetime.fromtimestamp(0, timezone.utc)}}
    )
    if not resultado.modified_count:
        raise SystemExit("No se modificó ninguna sesión de prueba")
