# Conexión del frontend y backend

El contenedor frontend sirve las páginas y reenvía las rutas de autenticación y API a Gateway bajo el mismo origen. El modo de pruebas locales con Gateway y servicios nativos también puede servir la carpeta hermana de frontend.

| Pantalla | Operaciones |
| --- | --- |
| Catálogo y carrito | Inventory entrega el catálogo. El carrito conserva la selección en el navegador y Orders confirma el precio, el pedido y la reserva. |
| Registro y perfil | Auth activa el usuario una vez creado el perfil en Clients. El cliente puede consultar y editar su propio perfil. |
| Mis pedidos | Orders lista compras. GraphQL combina Orders e Inventory para el detalle. Se puede cancelar o iniciar un pago simulado mientras el pedido está pendiente. |
| Administración | Inventory acepta creación, edición, ajuste de existencias y eliminación. Orders valida las transiciones de despacho. |

Gateway agrega el encabezado de respuesta X-Request-ID e incluye el mismo identificador al validar en Auth y al reenviar a Orders. Los logs de Orders informan la verificación de credenciales y la consulta a MongoDB sin mostrar sus valores.
