"""Valida con el navegador y servicios nativos aislados mientras se habilita Compose."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from bson import ObjectId
from pymongo import MongoClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "tests"))

from test_integration import DBS, iniciar_entorno, limpiar_entorno, processes, urls


def verificar_persistencia(informe):
    compras = [reg for reg in informe["solicitudes"] if reg["prueba"] == "P04"]
    if not compras:
        return
    compra = compras[0]["valores"]
    with MongoClient("mongodb://127.0.0.1:27017", serverSelectionTimeoutMS=3500) as mongo:
        registro = mongo[DBS["orders"]].pedidos.find_one(
            {"_id": ObjectId(compra["pedido"])}, {"total": 1, "estado": 1}
        )
    assert registro and registro["total"] == compra["total"]
    informe["persistencia"].append({
        "prueba": "P04",
        "fuente": "MongoDB nativo, base temporal de la corrida",
        "registro": {"id": str(registro["_id"]), "total": registro["total"], "estado": registro["estado"]},
    })


def corroborar_trazas(carpeta, informe):
    for prueba in ("P07", "P11"):
        ids = [reg["idSolicitud"] for reg in informe["solicitudes"] if reg["prueba"] == prueba]
        if not ids:
            continue
        servicios = {}
        for nombre, proceso in processes_por_nombre.items():
            proceso.test_log.seek(0)
            log = proceso.test_log.read().decode("utf-8", errors="replace")
            servicios[nombre] = [linea for linea in log.splitlines() if ids[0] in linea]
        if prueba == "P07":
            validada = any("aceptada" in linea for linea in servicios["auth"])
            mongo = any("MongoDB" in linea for linea in servicios["orders"])
            assert validada and mongo
        else:
            assert not servicios["orders"]
            assert any("falta" in linea for linea in servicios["gateway"])
        lineas = [f"{nombre}: {linea}" for nombre, registros in servicios.items() for linea in registros]
        (carpeta / f"E04-{prueba}-traza-nativa.txt").write_text("\n".join(lineas) + "\n", encoding="utf-8")


processes_por_nombre = {}


def main():
    if len(sys.argv) != 3 or not re.fullmatch(r"NAT[0-9]{2}", sys.argv[1]) or sys.argv[2] not in ("escritorio", "movil"):
        raise SystemExit("Uso: python scripts/Ensayo-Nativo.py NAT05 escritorio | NAT06 movil")
    corrida, vista = sys.argv[1:]
    carpeta = ROOT / "evidencia" / corrida
    if carpeta.exists():
        raise SystemExit(f"Ya existe la corrida {corrida}")
    temporal = ROOT / ".local" / "tmp"
    temporal.mkdir(parents=True, exist_ok=True)
    try:
        _, servicios, _, _, _ = iniciar_entorno(limite_gateway=500)
        processes_por_nombre.update({"gateway": processes[-1], "auth": servicios["auth"], "orders": servicios["orders"]})
        codigo = subprocess.run(
            ["node", "scripts/browser/validar.mjs"], cwd=ROOT,
            env={**os.environ, "E3_BASE": urls["gateway"], "E3_MODE": "nativo", "E3_RUN": corrida,
                 "E3_VIEW": vista, "TMP": str(temporal), "TEMP": str(temporal),
                 "E3_PYTHON": sys.executable, "E3_NATIVE_IDENTIDAD": DBS["identity"]},
        ).returncode
        ruta = carpeta / "resultados.json"
        informe = json.loads(ruta.read_text(encoding="utf-8"))
        corroborar_trazas(carpeta, informe)
        verificar_persistencia(informe)
        ruta.write_text(json.dumps(informe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return codigo
    finally:
        limpiar_entorno()


if __name__ == "__main__":
    sys.exit(main())
