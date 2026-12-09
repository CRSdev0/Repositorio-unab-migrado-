"""Ejecuta los mismos escenarios HTTP sobre dos archivos de entrega de El Asador."""

import argparse
import hashlib
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile


ESCENARIO = '''
    from concurrent.futures import ThreadPoolExecutor

    producto_id = products[-1]["id"]
    detalle = f"/api/productos/{producto_id}"
    print("Catálogo público HTTP 200; stock inicial:", products[-1].get("stock", "sin campo"), flush=True)
    login_admin = admin.post("/auth/login", json={
        "correo": "admin@example.invalid", "password": "admin-" + SUFFIX,
    })
    assert login_admin.status_code == 200
    ajuste = admin.patch(detalle + "/stock", json={"stock": 1})
    print("Ajustar a una unidad, HTTP", ajuste.status_code, flush=True)
    assert ajuste.status_code == (200 if ES_VERSION_ACTUAL else 404), ajuste.text

    compra = {"direccion_despacho": "Direccion de prueba 123",
              "items": [{"product_id": producto_id, "cantidad": 1}]}
    clientes = (user, other)
    def pedir(i):
        return clientes[i].post("/api/pedidos", json=compra,
                                headers={"Idempotency-Key": f"comparacion-{i}"})

    with ThreadPoolExecutor(2) as pool:
        respuestas = list(pool.map(pedir, range(2)))
    estados = sorted(r.status_code for r in respuestas)
    print("Dos compras concurrentes, HTTP", estados, flush=True)
    assert estados == ([201, 409] if ajuste.status_code == 200 else [201, 201])

    i = next(i for i, r in enumerate(respuestas) if r.status_code == 201)
    pedido = respuestas[i].json()
    assert pedido["total"] == products[-1]["precio"]
    consulta = {
        "query": "query($id: ID!) { resumenPedido(id:$id) { id total items { producto { id } } } }",
        "variables": {"id": pedido["id"]},
    }
    for cliente in (clientes[i], clientes[1-i]):
        respuesta = cliente.post("/api/graphql", json=consulta)
        assert respuesta.status_code == 200
        datos = respuesta.json()
        assert not datos.get("errors"), datos
        resumen = datos["data"]["resumenPedido"]
        if cliente is clientes[i]:
            assert resumen["items"][0]["producto"]["id"] == producto_id
            assert resumen["total"] == pedido["total"]
        else:
            assert resumen is None
    print("Precio de Inventory y GraphQL: verificados; consulta ajena: null", flush=True)

    cancelacion = f"/api/pedidos/{pedido['id']}/cancelar"
    for _ in range(2):
        respuesta = clientes[i].post(cancelacion)
        assert respuesta.status_code == 200 and respuesta.json()["estado"] == "CANCELADO"
    stock = admin.get("/api/admin/productos")
    assert stock.status_code == 200
    disponibilidad = next(p for p in stock.json() if p["id"] == producto_id)
    print("Cancelar dos veces, HTTP 200 y 200; stock final:", disponibilidad.get("stock", "sin campo"), flush=True)
    if ajuste.status_code == 200:
        assert disponibilidad["stock"] == 1

    credencial = locals().get("token") or env["VAULT_TOKEN"]
    respuesta = httpx.get(urls["vault"] + "/v1/sys/mounts", headers={"X-Vault-Token": credencial})
    print("La credencial de Gateway consulta montajes de Vault, HTTP", respuesta.status_code, flush=True)
    assert respuesta.status_code == (403 if ajuste.status_code == 200 else 200)
    return
'''


def comparar(archivo: Path, *, actual: bool):
    print(f"\n=== {archivo.name} ===", flush=True)
    with archivo.open("rb") as entrada:
        huella = hashlib.file_digest(entrada, "sha256").hexdigest()
    print(f"SHA-256: {huella}", flush=True)
    with TemporaryDirectory(prefix="el-asador-comparacion-") as carpeta, ZipFile(archivo) as paquete:
        paquete.extractall(carpeta)
        candidatos = list(Path(carpeta).glob("**/tests/test_integration.py"))
        if len(candidatos) != 1:
            raise ValueError("Se esperaba una sola suite de integración en el ZIP.")
        suite = candidatos[0]
        backend = suite.parents[1]
        graphql = backend / "graphql"
        if not (graphql / "node_modules" / "apollo-server-express").is_dir():
            comando = ["cmd", "/d", "/c", "npm"] if os.name == "nt" else ["npm"]
            subprocess.run([*comando, "ci", "--no-audit", "--no-fund"], cwd=graphql, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        codigo = suite.read_text(encoding="utf-8-sig")
        antes, marcador, despues = codigo.partition("    payload={")
        if not marcador:
            raise ValueError("La suite no tiene el punto de entrada esperado para la comparación.")
        prueba = suite.with_name("_comparacion_temporal.py")
        configuracion = f"    ES_VERSION_ACTUAL = {actual!r}\n"
        prueba.write_text(antes + configuracion + ESCENARIO + marcador + despues, encoding="utf-8")
        subprocess.run([sys.executable, str(prueba)], cwd=backend, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("anterior", type=Path)
    parser.add_argument("actual", type=Path)
    args = parser.parse_args()
    comparar(args.anterior.resolve(strict=True), actual=False)
    comparar(args.actual.resolve(strict=True), actual=True)
