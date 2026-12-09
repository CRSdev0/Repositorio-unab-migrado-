# Auditoría del backend de El Asador · Recuperación XP9

El alcance para el video es defender un flujo de pedidos verificable. La comparación parte del ZIP anterior disponible localmente y muestra cómo el mismo backend, que ya calculaba precios y agregaba datos con GraphQL, pasó a controlar existencias y a recuperarlas tras una interrupción. Confirmen en Canvas si el paquete anterior coincide con la entrega recibida.

## Qué quedó comprobado

| Área | Evidencia | Resultado comprobable |
| --- | --- | --- |
| Catálogo y concurrencia | [Comparación entre versiones](evidencia-comparacion.txt) | El paquete anterior acepta ambas compras simultáneas. La recuperación, con una unidad configurada, devuelve un 201 y un 409. |
| Persistencia y contratos | [Integración](evidencia-despues.txt), [contratos](contratos.md) | El stock es entero, el ajuste requiere rol administrativo, una edición de catálogo conserva las cantidades y el dato persiste al reiniciar. La migración conserva existencias configuradas y se puede repetir. |
| Fallo durante la reserva | [Pruebas dirigidas](evidencia-recuperacion.txt) | Inventory descuenta las dos líneas y se pierde la respuesta de la segunda. Se obtiene 503 con el pedido oculto. Reiniciar Orders y restablecer Inventory devuelve las unidades sin un reintento del cliente. |
| Confirmación en MongoDB | [Pruebas dirigidas](evidencia-recuperacion.txt) | Una escritura rechazada devuelve 503 y restituye el stock. Si MongoDB confirma y se pierde su respuesta, Orders relee el pedido y conserva la reserva. |
| Cancelación y pago | [Integración](evidencia-despues.txt), [pruebas dirigidas](evidencia-recuperacion.txt) | Cancelar dos veces devuelve las unidades una sola vez. El pago de prueba utiliza el total de Orders. El mismo pago histórico responde 201 y devuelve el mismo ID en ambas grafías. |
| Sesiones, secretos y límites | [Integración](evidencia-despues.txt), [política de Vault](../gateway/vault-policy.hcl) | La cookie HttpOnly, la revocación de sesión y el rol administrativo se verifican. El token de Gateway puede leer su ruta y recibe 403 al escribir o leer credenciales de otros servicios. Inventory comprueba la credencial técnica de reservas. |
| Agregación existente | [Comparación entre versiones](evidencia-comparacion.txt) | `resumenPedido` combina datos de Orders e Inventory para el dueño y devuelve `null` para otro cliente. Ya ocurría en el paquete anterior. |

La suite integral levanta procesos HTTP independientes, Vault y Apollo. Las pruebas dirigidas usan las aplicaciones reales y MongoDB local con bases desechables, e inyectan los fallos en el transporte o en el punto de confirmación. Ambas modalidades usan datos de ensayo.

Las salidas de texto documentan el ensayo previo del paquete local. Los informes [resultados.json](../tests/resultados.json) y [carga-resultados.json](../tests/carga-resultados.json) reúnen los códigos HTTP observados, el resultado de las suites y una medición complementaria del Gateway. La prueba de carga usa una sesión de ensayo y ráfagas limitadas sobre catálogo y GraphQL. El informe registra las condiciones, los objetivos y las muestras obtenidas.

## Qué debe verse en el video

| Criterio de recuperación | Peso | Evidencia que el equipo puede mostrar |
| --- | ---: | --- |
| Diagnóstico y priorización | 15 % | Comparación de las dos entregas y explicación del riesgo de aceptar dos compras por la última unidad. |
| Calidad técnica | 35 % | Filtro de stock y decremento atómico de Inventory, identificador estable de reserva, compensación en Orders y política de lectura Vault. |
| Demostración funcional | 30 % | Ajuste a una unidad, dos compras simultáneas, cancelación repetida, y una interrupción seguida de recuperación del stock. |
| Pruebas reproducibles | 15 % | Comandos del README y resultados de integración, comparación y fallos controlados. Identificar HTTP esperado y observado. |
| Dominio técnico | 5 % | Explicar qué servicio es dueño de cada dato, qué ocurre si se pierde una respuesta y por qué se conserva la clave de idempotencia al consultar un resultado incierto. |

## Ensayo de grabación

1. Extraer el ZIP en una carpeta independiente y seguir [los requisitos del README](../README.md). Usar MongoDB local y cuentas de prueba.
2. Desde `Backend`, ejecutar las pruebas dirigidas con el comando del [README](../README.md). Para la comparación, ejecutar `python tests/comparar_versiones.py <ZIP anterior> <ZIP final>` con el entorno virtual activo. Las pruebas levantan sus procesos y bases temporales.
3. Mostrar los resultados de la última unidad en ambas versiones. Detenerse en `201 / 201` y `201 / 409`. Explicar qué cambia en el contrato y mostrar el stock final al cancelar.
4. Ejecutar `tests/test_recuperacion.py` y explicar la secuencia de stock `10/10 → 8/8 → 10/10`. El estado `COMPENSANDO` persiste durante la interrupción. El pedido fallido queda fuera del listado.
5. Mostrar la salida de la suite integral, la política Vault y la prueba de GraphQL dueño/ajeno. Usar el resultado de la suite para apoyar la parte de pruebas y el escenario ejecutado en pantalla para la demostración funcional.
6. Grabar con participación de todos. Completar los minutos reales en la matriz y subir código, video y matriz a Canvas.

## Límites del alcance

- El flujo de compra se demuestra por API. La conexión del frontend queda pendiente en esta rama.
- El reconciliador recupera pedidos cuya creación quedó incompleta. Un pedido creado correctamente y todavía impago no expira automáticamente. La cancelación o confirmación de pago que se interrumpe requiere reintento. Las reservas terminales se registran dentro del producto y aún requieren una política de archivado para operar a escala.
- La demostración usa HTTP, localhost y Vault en modo desarrollo. El token raíz se usa para la configuración. La suite comprueba la restricción del token de Gateway durante la ejecución.
- El alcance incluye la verificación de GraphQL existente. El ADR de analítica y gRPC, TLS y el aislamiento por contenedores quedan fuera de esta demostración.
