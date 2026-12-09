import asyncio
import hashlib
import json
import logging
import os
import secrets
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta, timezone

import httpx
from bson import ObjectId
from fastapi import Depends, FastAPI, Header, HTTPException
from motor.motor_asyncio import AsyncIOMotorClient
from pydantic import BaseModel, Field, StringConstraints
from typing import Annotated
from pymongo.errors import DuplicateKeyError, PyMongoError


@asynccontextmanager
async def lifespan(app: FastAPI):
    for key in ("ORDERS_INTERNAL_SECRET", "ORDERS_INVENTORY_SECRET", "PAYMENTS_ORDERS_SECRET"):
        if not os.getenv(key):
            raise RuntimeError(f"{key} no está configurado")
    uri = os.getenv("ORDERS_MONGODB_URI", "mongodb://127.0.0.1:27017/el_asador_orders")
    client = AsyncIOMotorClient(uri, serverSelectionTimeoutMS=5000, tz_aware=True)
    try:
        await client.admin.command("ping")
        app.state.pedidos = client.get_default_database().pedidos
        await app.state.pedidos.create_index([("user_id", 1), ("idempotency_key", 1)], unique=True)
        await app.state.pedidos.create_index([("estado", 1), ("fecha", 1)])
        reconciliador = asyncio.create_task(reconciliar_reservas())
        try:
            yield
        finally:
            reconciliador.cancel()
            with suppress(asyncio.CancelledError):
                await reconciliador
    finally:
        client.close()


app = FastAPI(title="El Asador - Pedidos", lifespan=lifespan)
logger = logging.getLogger("uvicorn.error")
RESERVA_INCOMPLETA_MAXIMA = timedelta(minutes=5)
INTERVALO_COMPENSACION = 3


def verificar_secreto(nombre: str, recibido: str):
    esperado = os.getenv(nombre, "")
    if not esperado or not secrets.compare_digest(recibido.encode(), esperado.encode()):
        raise HTTPException(status_code=403, detail="Servicio no autorizado")


def verificar_gateway(x_gateway_secret: str = Header(default=""), x_request_id: str = Header(default="-")):
    try:
        verificar_secreto("ORDERS_INTERNAL_SECRET", x_gateway_secret)
    except HTTPException:
        logger.info("[%s] Secreto interno rechazado", x_request_id)
        raise
    logger.info("[%s] Secreto interno aceptado", x_request_id)


def identidad(x_authenticated_user: str = Header(default="")):
    if not x_authenticated_user:
        raise HTTPException(status_code=401, detail="Identidad requerida")
    return x_authenticated_user


class ItemIn(BaseModel):
    product_id: str = Field(min_length=1, max_length=80)
    cantidad: int = Field(strict=True, gt=0, le=100)


class PedidoIn(BaseModel):
    direccion_despacho: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=300)]
    items: list[ItemIn] = Field(min_length=1, max_length=50)


class CambioEstado(BaseModel):
    estado: str


class CambioPago(BaseModel):
    estado: str
    pago_id: str = Field(min_length=1, max_length=100)


def salida(doc):
    return {"id": str(doc["_id"]), "fecha": doc["fecha"], "estado": doc["estado"],
            "total": doc["total"], "direccion_despacho": doc["direccion_despacho"],
            "items": doc["items"]}


def id_valido(valor):
    if not ObjectId.is_valid(valor):
        raise HTTPException(status_code=400, detail="ID de pedido inválido")
    return ObjectId(valor)


@app.get("/health")
def health():
    return {"status": "ok", "service": "orders"}


async def cambiar_pedido(doc, estado, **campos):
    return await app.state.pedidos.find_one_and_update(
        {"_id": doc["_id"], "estado": doc["estado"]},
        {"$set": {"estado": estado, **campos}}, return_document=True,
    ) or await app.state.pedidos.find_one({"_id": doc["_id"]})


def inventario_base():
    return os.getenv("INVENTORY_URL", "http://127.0.0.1:8098").rstrip("/")


def reserva_url(pedido_id, producto_id):
    return f"{inventario_base()}/internal/productos/{producto_id}/reservas/{pedido_id}"


def encabezado_reserva():
    return {"X-Service-Secret": os.environ["ORDERS_INVENTORY_SECRET"]}


async def aplicar_a_reservas(doc, accion):
    # Los pedidos previos a la migración carecen de cantidades reservadas.
    try:
        async with httpx.AsyncClient(timeout=3.0, headers=encabezado_reserva()) as client:
            for producto_id in doc.get("cantidades", {}):
                respuesta = await client.put(f"{reserva_url(doc['_id'], producto_id)}/{accion}")
                respuesta.raise_for_status()
    except httpx.HTTPError as exc:
        logger.warning("Acción %s pendiente para pedido %s: %s", accion, doc["_id"], type(exc).__name__)
        raise HTTPException(status_code=503, detail="Reservas pendientes de reconciliación. Reintente la operación.") from exc


async def marcar_compensacion(doc, codigo, detalle):
    return await cambiar_pedido(doc, "COMPENSANDO", codigo_error=codigo, error=detalle)


async def compensar_pedido(doc):
    await aplicar_a_reservas(doc, "liberar")
    return await cambiar_pedido(doc, "CREACION_RECHAZADA")


async def reconciliar_reservas():
    while True:
        try:
            vencimiento = datetime.now(timezone.utc) - RESERVA_INCOMPLETA_MAXIMA
            pendientes = app.state.pedidos.find({"$or": [
                {"estado": "COMPENSANDO"},
                {"estado": "RESERVANDO", "fecha": {"$lt": vencimiento}},
            ]})
            async for doc in pendientes:
                try:
                    if doc["estado"] == "RESERVANDO":
                        doc = await marcar_compensacion(
                            doc, 503, "La creación quedó interrumpida. Use una clave nueva.",
                        )
                    if doc["estado"] == "COMPENSANDO":
                        await compensar_pedido(doc)
                except HTTPException:
                    # La reserva sigue persistida para el siguiente intento.
                    continue
        except PyMongoError:
            logger.warning("No fue posible consultar o actualizar las compensaciones")
        await asyncio.sleep(INTERVALO_COMPENSACION)


async def reservar_pedido(doc):
    items = []
    try:
        async with httpx.AsyncClient(timeout=3.0, headers=encabezado_reserva()) as client:
            for producto_id, cantidad in doc["cantidades"].items():
                respuesta = await client.put(reserva_url(doc["_id"], producto_id), json={"cantidad": cantidad})
                if respuesta.status_code in (404, 409):
                    detalle = ("Producto no encontrado" if respuesta.status_code == 404
                               else "Producto deshabilitado o stock insuficiente")
                    return await marcar_compensacion(doc, 400 if respuesta.status_code == 404 else 409, detalle)
                respuesta.raise_for_status()
                reserva = respuesta.json()
                items.append({"product_id": producto_id, "nombre": reserva["nombre"],
                              "cantidad": cantidad, "precio_unitario": reserva["precio"]})
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        logger.warning("Reserva interrumpida para pedido %s: %s", doc["_id"], type(exc).__name__)
        return await marcar_compensacion(
            doc, 503, "La creación se revirtió por un fallo de Inventory. Use una clave nueva.",
        )
    total = sum(item["cantidad"] * item["precio_unitario"] for item in items)
    try:
        return await cambiar_pedido(doc, "PENDIENTE_PAGO", items=items, total=total)
    except PyMongoError as exc:
        # Una escritura puede haber quedado confirmada aunque su respuesta se pierda.
        # Releemos el estado antes de decidir si corresponde revertir las reservas.
        logger.warning("Confirmación de pedido pendiente: %s", doc["_id"])
        try:
            actual = await app.state.pedidos.find_one({"_id": doc["_id"]})
            if actual and actual["estado"] == "RESERVANDO":
                return await marcar_compensacion(
                    actual, 503, "No se pudo guardar el pedido. Use una clave nueva.",
                )
            if actual:
                return actual
        except PyMongoError:
            logger.warning("Estado del pedido %s pendiente de reconciliación", doc["_id"])
        raise HTTPException(status_code=503, detail="Confirmación pendiente. Reintente con la misma clave.") from exc


@app.post("/pedidos", status_code=201, dependencies=[Depends(verificar_gateway)])
async def crear_pedido(datos: PedidoIn, user_id: str = Depends(identidad), idempotency_key: str = Header(default="", alias="Idempotency-Key")):
    if not idempotency_key or len(idempotency_key) > 100:
        raise HTTPException(status_code=400, detail="Se requiere Idempotency-Key de hasta 100 caracteres")
    huella = hashlib.sha256(json.dumps(datos.model_dump(), sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    clave = {"user_id": user_id, "idempotency_key": idempotency_key}
    pedido = await app.state.pedidos.find_one(clave)
    if not pedido:
        cantidades = {}
        for item in datos.items:
            if not ObjectId.is_valid(item.product_id):
                raise HTTPException(status_code=400, detail="Producto no encontrado")
            producto_id = str(ObjectId(item.product_id))
            cantidades[producto_id] = cantidades.get(producto_id, 0) + item.cantidad
        pedido = {**clave, "_id": ObjectId(), "huella": huella, "cantidades": cantidades,
                  "fecha": datetime.now(timezone.utc), "estado": "RESERVANDO",
                  "direccion_despacho": datos.direccion_despacho}
        try:
            await app.state.pedidos.insert_one(pedido)
        except DuplicateKeyError:
            pedido = await app.state.pedidos.find_one(clave)
    if pedido["huella"] != huella:
        raise HTTPException(status_code=409, detail="La clave ya se usó para otro pedido")
    if pedido["estado"] == "RESERVANDO":
        pedido = await reservar_pedido(pedido)
    if pedido["estado"] == "COMPENSANDO":
        pedido = await compensar_pedido(pedido)
    if pedido["estado"] == "CREACION_RECHAZADA":
        raise HTTPException(status_code=pedido["codigo_error"], detail=pedido["error"])
    return salida(pedido)


@app.get("/pedidos", dependencies=[Depends(verificar_gateway)])
async def listar_pedidos(user_id: str = Depends(identidad), x_authenticated_roles: str = Header(default=""), x_request_id: str = Header(default="-")):
    roles = x_authenticated_roles.split(",")
    filtro = {"total": {"$exists": True}}
    if "admin" not in roles:
        filtro["user_id"] = user_id
    logger.info("[%s] Consultando pedidos en MongoDB", x_request_id)
    pedidos = [salida(doc) async for doc in app.state.pedidos.find(filtro).sort("fecha", -1)]
    logger.info("[%s] Consulta MongoDB completada: %d pedido(s)", x_request_id, len(pedidos))
    return pedidos


@app.get("/pedidos/{pedido_id}", dependencies=[Depends(verificar_gateway)])
async def obtener_pedido(pedido_id: str, user_id: str = Depends(identidad), x_authenticated_roles: str = Header(default="")):
    filtro = {"_id": id_valido(pedido_id), "total": {"$exists": True}}
    if "admin" not in x_authenticated_roles.split(","):
        filtro["user_id"] = user_id
    doc = await app.state.pedidos.find_one(filtro)
    if not doc:
        raise HTTPException(status_code=404, detail="Pedido no encontrado")
    return salida(doc)


@app.post("/pedidos/{pedido_id}/cancelar", dependencies=[Depends(verificar_gateway)])
async def cancelar_pedido(pedido_id: str, user_id: str = Depends(identidad)):
    identificador = id_valido(pedido_id)
    doc = await app.state.pedidos.find_one({"_id": identificador, "user_id": user_id, "total": {"$exists": True}})
    if not doc:
        raise HTTPException(status_code=404, detail="Pedido no encontrado")
    if doc["estado"] == "PENDIENTE_PAGO":
        doc = await cambiar_pedido(doc, "CANCELANDO")
    if doc["estado"] == "CANCELANDO":
        await aplicar_a_reservas(doc, "liberar")
        doc = await cambiar_pedido(doc, "CANCELADO")
    if doc["estado"] == "CANCELADO":
        return salida(doc)
    raise HTTPException(status_code=409, detail="El pedido no puede cancelarse en su estado actual")


@app.patch("/pedidos/{pedido_id}/estado", dependencies=[Depends(verificar_gateway)])
async def cambiar_estado(pedido_id: str, datos: CambioEstado, user_id: str = Depends(identidad), x_authenticated_roles: str = Header(default="")):
    if "admin" not in x_authenticated_roles.split(","):
        raise HTTPException(status_code=403, detail="Se requiere rol de administrador")
    anteriores = {"EN_PREPARACION": "PAGADO", "EN_CAMINO": "EN_PREPARACION", "ENTREGADO": "EN_CAMINO"}
    if datos.estado not in anteriores:
        raise HTTPException(status_code=400, detail="Estado no permitido")
    identificador = id_valido(pedido_id)
    doc = await app.state.pedidos.find_one_and_update(
        {"_id": identificador, "estado": anteriores[datos.estado]},
        {"$set": {"estado": datos.estado}}, return_document=True)
    if doc:
        return salida(doc)
    if not await app.state.pedidos.find_one({"_id": identificador}):
        raise HTTPException(status_code=404, detail="Pedido no encontrado")
    raise HTTPException(status_code=409, detail="Transición de estado no permitida")


@app.post("/internal/pedidos/{pedido_id}/pago")
async def aplicar_pago(pedido_id: str, datos: CambioPago, x_service_secret: str = Header(default="")):
    verificar_secreto("PAYMENTS_ORDERS_SECRET", x_service_secret)
    if datos.estado not in ("PAGADO", "PAGO_RECHAZADO"):
        raise HTTPException(status_code=400, detail="Estado de pago inválido")
    identificador = id_valido(pedido_id)
    doc = await app.state.pedidos.find_one({"_id": identificador, "total": {"$exists": True}})
    if not doc:
        raise HTTPException(status_code=404, detail="Pedido no encontrado")
    accion = "consumir" if datos.estado == "PAGADO" else "liberar"
    intermedio = "CONFIRMANDO_PAGO" if datos.estado == "PAGADO" else "RECHAZANDO_PAGO"
    if doc["estado"] == "PENDIENTE_PAGO":
        doc = await cambiar_pedido(doc, intermedio, pago_id=datos.pago_id, resultado_pago=datos.estado)
    if doc.get("pago_id") != datos.pago_id:
        raise HTTPException(status_code=409, detail="El pedido no admite este cambio de pago")
    if doc["estado"] == intermedio:
        await aplicar_a_reservas(doc, accion)
        doc = await cambiar_pedido(doc, datos.estado)
    if doc.get("resultado_pago", doc["estado"]) == datos.estado and doc["estado"] != intermedio:
        return salida(doc)
    raise HTTPException(status_code=409, detail="El pedido no admite este cambio de pago")
