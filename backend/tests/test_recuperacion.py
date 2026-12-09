"""Pruebas de fallos controlados con aplicaciones reales y MongoDB temporal."""

import asyncio
import importlib.util
import os
from contextlib import AsyncExitStack
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from bson import ObjectId
from pymongo import MongoClient
from pymongo.errors import OperationFailure


ROOT = Path(__file__).resolve().parents[1]
MONGO = "mongodb://127.0.0.1:27017"


def cargar(nombre):
    spec = importlib.util.spec_from_file_location(nombre, ROOT / "services" / nombre / "main.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


async def main(bases):
    inventory, orders, payments = (cargar(nombre) for nombre in ("inventory", "orders", "payments"))
    cliente_http = httpx.AsyncClient
    token_gateway = "gateway-de-prueba"
    identidad = {"X-Gateway-Secret": token_gateway, "X-Authenticated-User": "cliente-de-prueba"}
    config = {
        "MONGODB_URI": f"{MONGO}/{bases['inventory']}",
        "ORDERS_MONGODB_URI": f"{MONGO}/{bases['orders']}",
        "PAYMENTS_MONGODB_URI": f"{MONGO}/{bases['payments']}",
        "INTERNAL_GATEWAY_SECRET": token_gateway, "ORDERS_INTERNAL_SECRET": token_gateway,
        "PAYMENTS_INTERNAL_SECRET": token_gateway, "ORDERS_INVENTORY_SECRET": "reserva-de-prueba",
        "PAYMENTS_ORDERS_SECRET": "pago-de-prueba", "INVENTORY_URL": "http://inventory", "ORDERS_URL": "http://orders",
    }
    primero, segundo = ObjectId(), ObjectId()
    transportes = {nombre: httpx.ASGITransport(app=servicio.app) for nombre, servicio in
                   (("orders", orders), ("inventory", inventory), ("payments", payments))}
    fallo_reserva = True
    fallo_liberacion = True

    async def comunicacion(request):
        if request.url.host == "inventory":
            ruta = request.url.path
            if fallo_reserva and f"/{segundo}/reservas/" in ruta and ruta.count("/") == 5:
                # Inventory aplica el descuento, pero Orders pierde la respuesta.
                await transportes["inventory"].handle_async_request(request)
                raise httpx.ReadTimeout("Respuesta de reserva perdida", request=request)
            if fallo_liberacion and ruta.endswith("/liberar"):
                return httpx.Response(503)
        return await transportes[request.url.host].handle_async_request(request)

    def cliente_interno(**opciones):
        return cliente_http(transport=httpx.MockTransport(comunicacion), **opciones)

    with patch.dict(os.environ, config), patch.object(httpx, "AsyncClient", side_effect=cliente_interno):
        async with AsyncExitStack() as stack:
            await stack.enter_async_context(inventory.app.router.lifespan_context(inventory.app))
            await stack.enter_async_context(payments.app.router.lifespan_context(payments.app))
            async with orders.app.router.lifespan_context(orders.app):
                productos = inventory.app.state.productos
                await productos.insert_many([
                    {"_id": p, "numero": i, "nombre": f"Plato {i}", "precio": 2500, "stock": 10, "disponible": True}
                    for i, p in enumerate((primero, segundo), 1)
                ])
                cliente = await stack.enter_async_context(
                    cliente_http(base_url="http://orders", transport=transportes["orders"], headers=identidad)
                )
                pagador = await stack.enter_async_context(
                    cliente_http(base_url="http://payments", transport=transportes["payments"], headers=identidad)
                )

                async def stocks():
                    return [(await productos.find_one({"_id": p}))["stock"] for p in (primero, segundo)]

                async def pedido(clave, *ids):
                    return await cliente.post("/pedidos", headers={"Idempotency-Key": clave}, json={
                        "direccion_despacho": "Dirección de prueba 123",
                        "items": [{"product_id": str(p), "cantidad": 2} for p in ids],
                    })

                r = await pedido("respuesta-perdida", primero, segundo)
                assert r.status_code == 503, r.text
                assert await stocks() == [8, 8]
                doc = await orders.app.state.pedidos.find_one({"idempotency_key": "respuesta-perdida"})
                assert doc["estado"] == "COMPENSANDO"
                assert (await cliente.get("/pedidos")).json() == []
                print("Se pierde la segunda respuesta y falla la devolución: HTTP 503, stock 8/8, COMPENSANDO", flush=True)

            fallo_reserva = fallo_liberacion = False
            await stack.enter_async_context(orders.app.router.lifespan_context(orders.app))
            for _ in range(80):
                doc = await orders.app.state.pedidos.find_one({"idempotency_key": "respuesta-perdida"})
                if doc["estado"] == "CREACION_RECHAZADA":
                    break
                await asyncio.sleep(0.1)
            assert doc["estado"] == "CREACION_RECHAZADA" and await stocks() == [10, 10]
            print("Reinicio de Orders: stock 10/10 recuperado sin otra solicitud del cliente", flush=True)
            assert (await pedido("respuesta-perdida", primero, segundo)).status_code == 503
            assert (await cliente.get("/pedidos")).json() == []

            huerfano = ObjectId()
            async with cliente_http(transport=transportes["inventory"], base_url="http://inventory") as interno:
                r = await interno.put(f"/internal/productos/{primero}/reservas/{huerfano}",
                                      headers={"X-Service-Secret": config["ORDERS_INVENTORY_SECRET"]},
                                      json={"cantidad": 2})
            assert r.status_code == 200 and await stocks() == [8, 10]
            await orders.app.state.pedidos.insert_one({
                "_id": huerfano, "user_id": identidad["X-Authenticated-User"], "idempotency_key": "huerfano",
                "fecha": datetime.now(timezone.utc) - timedelta(minutes=6),
                "estado": "RESERVANDO", "cantidades": {str(primero): 2},
            })
            for _ in range(80):
                doc = await orders.app.state.pedidos.find_one({"_id": huerfano})
                if doc["estado"] == "CREACION_RECHAZADA":
                    break
                await asyncio.sleep(0.1)
            assert doc["estado"] == "CREACION_RECHAZADA" and await stocks() == [10, 10]
            print("Creación interrumpida y vencida: la reserva huérfana se devuelve", flush=True)

            cambio_real = orders.cambiar_pedido

            async def fallar_confirmacion(doc, estado, **campos):
                if estado == "PENDIENTE_PAGO":
                    raise OperationFailure("Fallo controlado de escritura")
                return await cambio_real(doc, estado, **campos)

            with patch.object(orders, "cambiar_pedido", side_effect=fallar_confirmacion):
                r = await pedido("mongo-falla", primero)
            assert r.status_code == 503 and await stocks() == [10, 10]
            print("Falla la escritura de confirmación: HTTP 503, stock restituido a 10/10", flush=True)

            async def perder_confirmacion(doc, estado, **campos):
                resultado = await cambio_real(doc, estado, **campos)
                if estado == "PENDIENTE_PAGO":
                    raise OperationFailure("Respuesta de MongoDB perdida tras confirmar")
                return resultado

            with patch.object(orders, "cambiar_pedido", side_effect=perder_confirmacion):
                r = await pedido("mongo-confirma", primero)
            assert r.status_code == 201 and await stocks() == [8, 10]
            print("MongoDB confirma aunque se pierde su respuesta: HTTP 201, se conserva la reserva", flush=True)

            ahora = datetime.now(timezone.utc)
            pedido_viejo = ObjectId("abcdef" + uuid4().hex[:18])
            pago_id = ObjectId()
            await orders.app.state.pedidos.insert_one({
                "_id": pedido_viejo, "user_id": identidad["X-Authenticated-User"], "idempotency_key": "legado",
                "fecha": ahora - timedelta(days=1), "estado": "PAGADO", "total": 2500,
                "direccion_despacho": "Dirección de prueba 123", "items": [],
            })
            await payments.app.state.pagos.insert_one({
                "_id": pago_id, "pedido_id": str(pedido_viejo).upper(), "user_id": identidad["X-Authenticated-User"],
                "fecha": ahora - timedelta(days=1), "estado": "APROBADO", "monto": 2500,
            })
            for valor in (str(pedido_viejo), str(pedido_viejo).upper()):
                r = await pagador.post("/pagos", json={"pedido_id": valor})
                assert r.status_code == 201 and r.json()["id"] == str(pago_id), r.text
            assert await payments.app.state.pagos.count_documents({}) == 1
            print("Pago histórico con ID en ambas grafías: HTTP 201 y 201, un solo pago", flush=True)


if __name__ == "__main__":
    sufijo = uuid4().hex[:12]
    bases = {k: f"el_asador_recuperacion_{sufijo}_{k}" for k in ("inventory", "orders", "payments")}
    try:
        asyncio.run(main(bases))
    finally:
        with MongoClient(MONGO, serverSelectionTimeoutMS=3000) as mongo:
            for base in bases.values():
                mongo.drop_database(base)
