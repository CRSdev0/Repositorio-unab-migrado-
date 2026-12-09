# Contratos principales

En Compose todas las rutas públicas se acceden a través de `http://localhost:8080` por el proxy del frontend. Las rutas autenticadas usan la cookie HttpOnly entregada al iniciar sesión. Las respuestas del Gateway incluyen X-Request-ID para vincular Network con los logs internos.

| Método | Ruta | Acceso | Función |
| --- | --- | --- | --- |
| POST | `/auth/register` | Público | Registrar identidad y perfil de cliente |
| POST | `/auth/login` | Público | Iniciar sesión con correo y contraseña |
| GET | `/auth/me` | Sesión | Consultar identidad y roles |
| POST | `/auth/logout` | Sesión | Revocar la sesión |
| GET | `/api/productos` | Público | Consultar platos disponibles |
| GET | `/api/productos/{id}` | Público | Consultar un plato disponible |
| GET | `/api/admin/productos` | Administrador | Consultar todos los platos |
| POST, PUT, DELETE | `/api/productos` o `/api/productos/{id}` | Administrador | Administrar productos |
| PATCH | `/api/productos/{id}/stock` | Administrador | Fijar existencias disponibles con `{"stock": 12}` |
| GET, PUT | `/api/clientes/me` | Sesión | Consultar o modificar el perfil propio |
| GET, POST | `/api/pedidos` | Sesión | Consultar pedidos o crear uno |
| GET | `/api/pedidos/{id}` | Propietario o administrador | Consultar pedido |
| POST | `/api/pedidos/{id}/cancelar` | Propietario | Cancelar pedido pendiente de pago |
| PATCH | `/api/pedidos/{id}/estado` | Administrador | Avanzar estado de despacho |
| POST | `/api/pagos` | Sesión | Procesar pago de prueba de un pedido propio |
| GET | `/api/pagos/{id}` | Propietario | Consultar pago de prueba |
| POST | `/api/graphql` | Sesión | Consultar resumen de pedido |

Para crear un pedido, enviar la cabecera `Idempotency-Key` con una clave única de la operación y un JSON como:

```json
{
  "direccion_despacho": "Dirección de prueba 123",
  "items": [{ "product_id": "ID_DE_MONGODB", "cantidad": 2 }]
}
```

Inventory devuelve el nombre y precio guardados en la reserva y Orders calcula el total. Los productos repetidos se agrupan. Repetir la misma clave y contenido devuelve el mismo pedido. Usar esa clave con otro contenido devuelve 409.

Un producto se puede comprar si `disponible` es verdadero y quedan suficientes unidades. La edición ordinaria conserva el stock. Un ajuste de stock establece la cantidad disponible sin incluir las unidades ya reservadas y requiere un entero no negativo. Borrar un producto con una reserva activa devuelve 409.

Si falta stock, Orders devuelve 409 después de liberar las unidades ya reservadas del mismo pedido. Si pierde comunicación durante una reserva, registra una compensación y devuelve 503. Orders reintenta la liberación en segundo plano. Si el cliente recibe un 503 sin saber el resultado, debe consultar con la misma clave. Si la respuesta confirma la reversión y pide una clave nueva, puede iniciar otro intento con esa clave. La cancelación es idempotente y libera el stock de un pedido pendiente. Tras un 503 al cancelar, repita sobre el mismo pedido.

Para probar el pago, enviar a `/api/pagos` el cuerpo `{ "pedido_id": "ID_DEL_PEDIDO" }`. La respuesta indica `modo: PRUEBA`: no se realiza ningún cobro. Una vez aprobado el pago de prueba, el administrador puede avanzar el pedido mediante `PATCH /api/pedidos/{id}/estado` con los estados `EN_PREPARACION`, `EN_CAMINO` y `ENTREGADO`, en ese orden.

Consulta GraphQL de ejemplo:

```graphql
query Resumen($id: ID!) {
  resumenPedido(id: $id) {
    id estado total
    items { cantidad precio_unitario producto { id nombre } }
  }
}
```

GraphQL consulta Orders e Inventory. Si el pedido no pertenece al cliente, devuelve `null`. El administrador puede consultar pedidos de otros clientes. La reserva y su cierre usan los endpoints privados `PUT /internal/productos/{id}/reservas/{pedido_id}` y `PUT /internal/productos/{id}/reservas/{pedido_id}/{liberar|consumir}`. Inventory comprueba la credencial de Orders para ambas operaciones. La confirmación de pago es interna y requiere una credencial diferente.
