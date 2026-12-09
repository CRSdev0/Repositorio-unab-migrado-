"""Ejecuta las suites de XP9 y genera un informe JSON sin credenciales."""

import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path


TESTS = Path(__file__).resolve().parent
SUITES = ("test_integration.py", "test_recuperacion.py")


def ejecutar(nombre, ruta_http):
    reloj = time.perf_counter()
    resultado = subprocess.run(
        [sys.executable, str(TESTS / nombre)], cwd=TESTS.parent,
        env={**os.environ, "XP9_RESULTADOS_HTTP": str(ruta_http), "PYTHONIOENCODING": "utf-8"},
        capture_output=True, encoding="utf-8", errors="replace",
    )
    segundos = time.perf_counter() - reloj
    comprobaciones = [linea.removesuffix(": OK") for linea in resultado.stdout.splitlines() if linea.endswith(": OK")]
    salida = {
        "script": nombre,
        "codigo_salida": resultado.returncode,
        "duracion_s": round(segundos, 3),
        "comprobaciones_anunciadas": comprobaciones,
    }
    if nombre == "test_integration.py":
        salida["comprobaciones_http"] = json.loads(ruta_http.read_text(encoding="utf-8")) if ruta_http.is_file() else []
    elif resultado.returncode == 0:
        salida["casos_verificados"] = [linea for linea in resultado.stdout.splitlines() if linea.strip()]
    if resultado.returncode != 0:
        salida["estado"] = "fallo"
        print(f"{nombre} falló. Ejecútelo directamente para ver el diagnóstico.", file=sys.stderr, flush=True)
    else:
        salida["estado"] = "ok"
        print(f"{nombre} completado en {segundos:.1f} s", flush=True)
    return salida


def main():
    fecha_inicio = datetime.now(timezone.utc).isoformat()
    with tempfile.TemporaryDirectory(prefix="xp9-http-") as temporal:
        suites = [ejecutar(nombre, Path(temporal) / "http.json") for nombre in SUITES]
    ok = all(suite["estado"] == "ok" for suite in suites)
    informe = {
        "proyecto": "El Asador · recuperación XP9",
        "codigo_backend_auditado": os.getenv("XP9_VERSION_BACKEND"),
        "inicio_utc": fecha_inicio,
        "entorno": {"sistema": platform.system(), "python": platform.python_version(),
                    "alcance": "localhost y bases MongoDB temporales"},
        "estado": "ok" if ok else "fallo",
        "suites": suites,
    }
    destino = TESTS / "resultados.json"
    destino.write_text(json.dumps(informe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(destino, flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
