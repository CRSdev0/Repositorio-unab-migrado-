# Arquitectura del backend

El backend incluye Inventory, Orders, Clients, Payments, Auth, API Gateway y GraphQL. El frontend local usa Gateway para iniciar sesión y consultar Mis pedidos. El flujo de compra de la recuperación se demuestra por API.

```mermaid
flowchart LR
    C[Cliente] --> G[API Gateway]
    G --> A[Auth Service]
    G --> I[Inventory]
    G --> CL[Clients]
    G --> O[Orders]
    G --> P[Payments simulado]
    G --> Q[GraphQL Gateway]
    G --> V[Vault]
    Q --> O
    Q --> I
    O --> I
    P --> O
    A --> DA[(Identidades y sesiones)]
    I --> DI[(Productos)]
    CL --> DC[(Perfiles)]
    O --> DO[(Pedidos)]
    P --> DP[(Pagos)]
```

Cada microservicio con persistencia usa una base MongoDB lógica en el puerto 27017 del entorno local.

| Proceso | Puerto local | Base o función |
| --- | ---: | --- |
| Gateway | 8000 | Enrutamiento, sesión y frontend estático |
| Auth | 8100 | `el_asador_identity` |
| Inventory | 8098 | `el_asador_inventory` |
| Clients | 8110 | `el_asador_clients` |
| Orders | 8111 | `el_asador_orders` |
| Payments | 8112 | `el_asador_payments` |
| GraphQL | 8090 | Agregación HTTP de Orders e Inventory |
| Vault | 8200 | KV de desarrollo y políticas de acceso |

El despliegue de demostración usa localhost. Las pruebas automatizadas seleccionan otros puertos y nombres de bases para aislar los datos de ensayo.

## Entidades de negocio

```mermaid
classDiagram
    class Cliente {
        user_id
        nombre
        correo
        direccion
    }
    class Producto {
        id
        nombre
        descripcion
        precio
        disponible
        stock
    }
    class Reserva {
        pedido_id
        cantidad
        estado
    }
    class Pedido {
        id
        fecha
        estado
        total
        direccion_despacho
    }
    class DetallePedido {
        product_id
        nombre
        cantidad
        precio_unitario
    }
    Cliente "1" --> "0..*" Pedido : realiza
    Pedido "1" *-- "1..*" DetallePedido : contiene
    DetallePedido "0..*" --> "1" Producto : referencia
    Producto "1" *-- "0..*" Reserva : registra
```

El pedido guarda una copia del nombre y el precio obtenido al reservar. La relación con producto se representa mediante un identificador. Inventory conserva la reserva por pedido dentro del documento del producto, lo que permite actualizar la cantidad y la reserva mediante una sola operación de MongoDB.

## Reserva y compensación

```mermaid
sequenceDiagram
    participant C as Cliente
    participant G as Gateway
    participant O as Orders
    participant I as Inventory
    participant M as MongoDB de Inventory
    C->>G: POST /api/pedidos con Idempotency-Key
    G->>O: Solicitud autenticada
    O->>O: Guardar intención y agrupar cantidades
    loop Cada producto
        O->>I: Reservar por ID de pedido
        I->>M: Verificar habilitación y stock, descontar y guardar reserva
        M-->>I: Reserva existente, nueva o stock insuficiente
        I-->>O: Precio y cantidad, o 409
    end
    alt Todas las reservas completadas
        O->>O: Guardar total y estado PENDIENTE_PAGO
        O-->>G: 201
    else Error de negocio
        O->>O: Guardar estado COMPENSANDO
        O->>I: Liberar reservas de la intención
        O-->>G: 409 una vez compensado
    end
```

Los pagos aprobados consumen las reservas. Una cancelación de un pedido pendiente o un pago rechazado las libera. Si una solicitud de reserva falla o su respuesta se pierde, Orders persiste `COMPENSANDO` y reintenta la liberación al recuperarse Inventory, incluso después de reiniciar Orders. El proceso también revisa creaciones inconclusas con más de cinco minutos. Si se pierde la respuesta de MongoDB al confirmar, Orders relee el estado antes de decidir si compensa.

## Detalles de implementación

- Gateway consulta a Auth para validar sesiones opacas. Los clientes acceden a sus propios pedidos y pagos. El administrador consulta todos los pedidos y gestiona productos, stock y despacho.
- GraphQL consulta órdenes e inventario por HTTP y no lee directamente sus bases.
- Payments consulta y actualiza el pedido mediante la API de Orders.
- El registro coordina Auth Service y Clients a través del gateway; puede reintentarse ante una interrupción.
- Vault separa las credenciales técnicas de reservas y confirmación de pagos. El token de Gateway solo puede leer su propia ruta. Orders e Inventory comprueban un secreto específico antes de reservar o liberar.
