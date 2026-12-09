"""Mide catálogo y GraphQL contra el Gateway local de El Asador."""

import asyncio
import json
import math
import os
import platform
import statistics
import sys
import time
from collections import Counter
from datetime import datetime, timezone

import httpx

from test_integration import ROOT, SUFFIX, check, iniciar_entorno, limpiar_entorno, urls


CONCURRENCIAS = (5, 10, 20)
RONDAS = 4
LIMITE_GATEWAY = 1000
OBJETIVOS_P95_MS = {"catalogo": 1500, "graphql": 3000}
OBJETIVO_ERROR_PCT = 0


async def medir(cliente, metodo, ruta, contenido, validar):
    inicio = time.perf_counter()
    try:
        respuesta = await cliente.request(metodo, ruta, json=contenido)
    except httpx.RequestError as error:
        return {"latencia_ms": round((time.perf_counter() - inicio) * 1000, 3),
                "http": None, "error": type(error).__name__}
    latencia = round((time.perf_counter() - inicio) * 1000, 3)
    error = None
    if respuesta.status_code != 200:
        error = "codigo_http_inesperado"
    else:
        try:
            if not validar(respuesta.json()):
                error = "contenido_inesperado"
        except (KeyError, TypeError, IndexError, ValueError):
            error = "respuesta_no_valida"
    return {"latencia_ms": latencia, "http": respuesta.status_code, "error": error}


async def escenario(cliente, nombre, metodo, ruta, contenido, validar, concurrencia):
    muestras = []
    inicio = time.perf_counter()
    for _ in range(RONDAS):
        muestras.extend(await asyncio.gather(*(
            medir(cliente, metodo, ruta, contenido, validar) for _ in range(concurrencia)
        )))
    segundos = time.perf_counter() - inicio
    tiempos = sorted(muestra["latencia_ms"] for muestra in muestras)
    errores = Counter(m["error"] for m in muestras if m["error"])
    tasa_error = 100 * sum(errores.values()) / len(muestras)
    p95 = tiempos[math.ceil(0.95 * len(tiempos)) - 1]
    return {
        "operacion": nombre, "metodo": metodo, "ruta": ruta, "concurrencia": concurrencia,
        "peticiones": len(muestras), "duracion_s": round(segundos, 3),
        "throughput_pet_s": round(len(muestras) / segundos, 3),
        "latencia_ms": {"min": tiempos[0], "mediana": statistics.median(tiempos), "p95": p95, "max": tiempos[-1]},
        "codigos_http": dict(Counter(str(m["http"]) for m in muestras if m["http"] is not None)),
        "errores": dict(errores), "tasa_error_pct": round(tasa_error, 3),
        "cumple_objetivo": p95 <= OBJETIVOS_P95_MS[nombre] and tasa_error <= OBJETIVO_ERROR_PCT,
        "muestras": muestras,
    }


async def ejecutar():
    async with httpx.AsyncClient(
        base_url=urls["gateway"], timeout=10, limits=httpx.Limits(max_connections=max(CONCURRENCIAS)),
    ) as cliente:
        credenciales = {"correo": "carga@example.invalid", "password": f"carga-{SUFFIX}"}
        check(await cliente.post("/auth/register", json={**credenciales, "nombre": "Cuenta de ensayo"}),
              201, "Cuenta de prueba de carga")
        check(await cliente.post("/auth/login", json=credenciales), 200, "Sesión de prueba de carga")
        productos = check(await cliente.get("/api/productos"), 200, "Catálogo inicial para carga").json()
        plato = productos[0]
        pedido = check(await cliente.post("/api/pedidos", headers={"Idempotency-Key": "carga-pedido"}, json={
            "direccion_despacho": "Dirección de prueba 123",
            "items": [{"product_id": plato["id"], "cantidad": 1}],
        }), 201, "Pedido inicial para carga").json()
        consulta = {
            "query": "query($id: ID!) { resumenPedido(id:$id) { id total items { cantidad producto { id nombre } } } }",
            "variables": {"id": pedido["id"]},
        }

        def validar_catalogo(data):
            return len(data) == len(productos) and all(p["stock"] > 0 for p in data)

        def validar_graphql(data):
            if data.get("errors"):
                return False
            resumen = data["data"]["resumenPedido"]
            return (resumen["id"] == pedido["id"] and resumen["total"] == plato["precio"]
                    and resumen["items"][0]["producto"]["id"] == plato["id"])

        operaciones = (
            ("catalogo", "GET", "/api/productos", None, validar_catalogo),
            ("graphql", "POST", "/api/graphql", consulta, validar_graphql),
        )
        resultados = []
        for nombre, metodo, ruta, contenido, validar in operaciones:
            for _ in range(2):
                prueba = await medir(cliente, metodo, ruta, contenido, validar)
                if prueba["error"]:
                    raise RuntimeError(f"El calentamiento de {nombre} falló: {prueba['error']}")
            for nivel in CONCURRENCIAS:
                informe = await escenario(cliente, nombre, metodo, ruta, contenido, validar, nivel)
                resultados.append(informe)
                print(f"{nombre}, concurrencia {nivel}, p95 {informe['latencia_ms']['p95']:.1f} ms, "
                      f"{informe['throughput_pet_s']:.1f} pet/s, {informe['tasa_error_pct']:.1f}% errores", flush=True)
    return resultados


def main():
    fecha_inicio = datetime.now(timezone.utc).isoformat()
    try:
        iniciar_entorno(limite_gateway=LIMITE_GATEWAY)
        escenarios = asyncio.run(ejecutar())
    finally:
        limpiar_entorno()
    ok = all(escenario["cumple_objetivo"] for escenario in escenarios)
    informe = {
        "proyecto": "El Asador · recuperación XP9",
        "codigo_backend_auditado": os.getenv("XP9_VERSION_BACKEND"),
        "inicio_utc": fecha_inicio,
        "entorno": {"sistema": platform.system(), "python": platform.python_version(),
                    "alcance": "Gateway HTTP en localhost, una sesión de prueba, catálogo sembrado y MongoDB temporal"},
        "metodo": {
            "tipo": "ráfagas cortas y secuenciales por escenario, sin tiempos de espera entre ráfagas",
            "concurrencias": CONCURRENCIAS, "rondas_por_escenario": RONDAS,
            "calentamiento_por_ruta": 2, "limite_gateway_pet_min": LIMITE_GATEWAY,
            "percentil_95": "rango más próximo (techo de 0.95 por número de muestras)",
            "throughput": "peticiones terminadas divididas por la duración del escenario",
            "objetivo_p95_ms": OBJETIVOS_P95_MS, "objetivo_tasa_error_pct": OBJETIVO_ERROR_PCT,
            "nota": "Hipótesis académica local. No estima demanda real, carga sostenida ni capacidad de producción.",
        },
        "total_peticiones_medidas": sum(e["peticiones"] for e in escenarios),
        "cumple_objetivos": ok,
        "escenarios": escenarios,
    }
    destino = ROOT / "tests" / "carga-resultados.json"
    destino.write_text(json.dumps(informe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(destino, flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
