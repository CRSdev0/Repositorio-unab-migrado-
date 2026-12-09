# El Asador - Backend

Backend local con API Gateway, Auth Service, Vault, inventory, clients, orders, payments y GraphQL. El inicio de sesión y la consulta de pedidos se prueban a través de la API. Cada servicio administra sus propios datos MongoDB.

## Requisitos e instalación

- Windows con Python 3, Node.js, MongoDB Community Server y Vault instalados.
- MongoDB ejecutándose en `127.0.0.1:27017`.
- PowerShell en la carpeta `Backend`.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
cd graphql
npm ci
node cargar-menu.js
cd ..
```

El último comando de Node inserta los seis platos de demostración con 20 unidades cada uno en `el_asador_inventory` y conserva los productos existentes. Las otras bases predeterminadas son `el_asador_identity`, `el_asador_clients`, `el_asador_orders` y `el_asador_payments`.

Si ya hay un catálogo, la migración fija en cero los registros sin stock y conserva los que ya tienen una cantidad. Seleccione explícitamente la base, ejecute `node graphql/migrar-stock.js` y luego ajuste las cantidades reales mediante `PATCH /api/productos/{id}/stock` con una sesión de administrador:

```powershell
$env:MONGODB_URI = 'mongodb://127.0.0.1:27017/el_asador_inventory'
node graphql/migrar-stock.js
```

## Inicio local

Los servicios usan varios procesos. Mantenga abierta cada terminal. Los comandos siguientes están pensados para PowerShell y deben ejecutarse desde esta carpeta, salvo la terminal de Vault. Esta configuración escucha solo en el computador local y es para desarrollo.

### 1. Vault

En una primera terminal:

```powershell
vault server -dev -dev-no-store-token
```

Copie temporalmente el token raíz que muestra Vault. El modo de desarrollo pierde sus secretos al detenerse; no use este modo en producción.

### 2. Configurar secretos e iniciar API Gateway

En una segunda terminal, desde `Backend`:

```powershell
$env:VAULT_ADDR = 'http://127.0.0.1:8200'
$env:VAULT_TOKEN = Read-Host 'Token raíz de Vault'
$nombres = 'auth_introspection_secret','inventory_secret','clients_secret','orders_secret','payments_secret','graphql_secret'
$valores = @{}
foreach ($nombre in $nombres) { $valores[$nombre] = python -c 'import secrets; print(secrets.token_hex(32))' }
$datos = @{ data = $valores } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "$env:VAULT_ADDR/v1/secret/data/gateway" -Headers @{ 'X-Vault-Token' = $env:VAULT_TOKEN } -ContentType 'application/json' -Body $datos | Out-Null
$pares = @{
    'orders-inventory' = 'orders_inventory_secret'
    'payments-orders' = 'payments_orders_secret'
}
foreach ($ruta in $pares.Keys) {
    $datoPar = @{ data = @{ ($pares[$ruta]) = (python -c 'import secrets; print(secrets.token_hex(32))') } } | ConvertTo-Json
    Invoke-RestMethod -Method Post -Uri "$env:VAULT_ADDR/v1/secret/data/$ruta" -Headers @{ 'X-Vault-Token' = $env:VAULT_TOKEN } -ContentType 'application/json' -Body $datoPar | Out-Null
}
vault policy write el-asador-gateway gateway/vault-policy.hcl
if ($LASTEXITCODE -ne 0) { throw 'No se pudo instalar la política de Vault' }
$tokenGateway = vault token create -policy=el-asador-gateway -no-default-policy -ttl=2h -field=token
if ($LASTEXITCODE -ne 0) { throw 'No se pudo emitir la credencial de Gateway' }
$env:VAULT_TOKEN = $tokenGateway
Remove-Variable tokenGateway,datoPar
Remove-Variable valores,datos
.\.venv\Scripts\python.exe -m uvicorn gateway:app --app-dir gateway --host 127.0.0.1 --port 8000
```

Los secretos se generan para esta ejecución y se guardan en Vault. Gateway ejecuta con una credencial de lectura sobre `secret/data/gateway`, con una vigencia de dos horas. Si vence, emita otra con el token de configuración y reinicie Gateway con la nueva credencial. Los servicios de destino deben estar iniciados para atender las operaciones.

### 3. Obtener los secretos para cada servicio

Abra una terminal nueva **por cada servicio**. En cada una, vaya a la carpeta `Backend` y ejecute primero:

```powershell
$tokenVault = Read-Host 'Token raíz de Vault'
$cabecerasVault = @{ 'X-Vault-Token' = $tokenVault }
$secretos = (Invoke-RestMethod -Uri 'http://127.0.0.1:8200/v1/secret/data/gateway' -Headers $cabecerasVault).data.data
```

Luego, en esa misma terminal, ejecute solo el bloque correspondiente a cada servicio y déjela abierta:

**Auth Service**, puerto 8100:

```powershell
$env:AUTH_INTROSPECTION_SECRET = $secretos.auth_introspection_secret
$env:ADMIN_CORREO = Read-Host 'Correo del administrador inicial'
$env:ADMIN_PASSWORD = Read-Host 'Contraseña del administrador inicial'
Remove-Variable secretos,tokenVault,cabecerasVault
.\.venv\Scripts\python.exe -m uvicorn auth_service:app --app-dir services --host 127.0.0.1 --port 8100
```

El administrador se crea solo si el correo aún no existe. Cambiar las variables posteriormente no reemplaza la contraseña de una cuenta existente.

**Inventory**, puerto 8098:

```powershell
$env:INTERNAL_GATEWAY_SECRET = $secretos.inventory_secret
$env:ORDERS_INVENTORY_SECRET = (Invoke-RestMethod -Uri 'http://127.0.0.1:8200/v1/secret/data/orders-inventory' -Headers $cabecerasVault).data.data.orders_inventory_secret
Remove-Variable secretos,tokenVault,cabecerasVault
.\.venv\Scripts\python.exe -m uvicorn main:app --app-dir services/inventory --host 127.0.0.1 --port 8098
```

**Clients**, puerto 8110:

```powershell
$env:CLIENTS_INTERNAL_SECRET = $secretos.clients_secret
Remove-Variable secretos,tokenVault,cabecerasVault
.\.venv\Scripts\python.exe -m uvicorn main:app --app-dir services/clients --host 127.0.0.1 --port 8110
```

**Orders**, puerto 8111:

```powershell
$env:ORDERS_INTERNAL_SECRET = $secretos.orders_secret
$env:ORDERS_INVENTORY_SECRET = (Invoke-RestMethod -Uri 'http://127.0.0.1:8200/v1/secret/data/orders-inventory' -Headers $cabecerasVault).data.data.orders_inventory_secret
$env:PAYMENTS_ORDERS_SECRET = (Invoke-RestMethod -Uri 'http://127.0.0.1:8200/v1/secret/data/payments-orders' -Headers $cabecerasVault).data.data.payments_orders_secret
Remove-Variable secretos,tokenVault,cabecerasVault
.\.venv\Scripts\python.exe -m uvicorn main:app --app-dir services/orders --host 127.0.0.1 --port 8111
```

**Payments**, puerto 8112:

```powershell
$env:PAYMENTS_INTERNAL_SECRET = $secretos.payments_secret
$env:ORDERS_INTERNAL_SECRET = $secretos.orders_secret
$env:PAYMENTS_ORDERS_SECRET = (Invoke-RestMethod -Uri 'http://127.0.0.1:8200/v1/secret/data/payments-orders' -Headers $cabecerasVault).data.data.payments_orders_secret
Remove-Variable secretos,tokenVault,cabecerasVault
.\.venv\Scripts\python.exe -m uvicorn main:app --app-dir services/payments --host 127.0.0.1 --port 8112
```

**GraphQL**, puerto 8090:

```powershell
$env:GRAPHQL_INTERNAL_SECRET = $secretos.graphql_secret
$env:ORDERS_INTERNAL_SECRET = $secretos.orders_secret
$env:INVENTORY_INTERNAL_SECRET = $secretos.inventory_secret
Remove-Variable secretos,tokenVault,cabecerasVault
node graphql/server.js
```

## Consultas y contratos

El catálogo público se puede consultar en `http://127.0.0.1:8000/api/productos`. La documentación del gateway está en `http://127.0.0.1:8000/docs`. Los contratos y ejemplos se describen en [docs/contratos.md](docs/contratos.md), y el mapa de servicios en [docs/arquitectura.md](docs/arquitectura.md).

El pago de prueba registra una aprobación simulada. El catálogo público muestra productos habilitados con stock positivo. Orders reserva unidades antes de confirmar el pedido y calcula el total en pesos chilenos con precios de Inventory.

## Pruebas

Con MongoDB activo y todos los puertos de prueba disponibles, desde `Backend`:

```powershell
.\.venv\Scripts\python.exe tests/test_integration.py
```

La prueba inicia Vault y los servicios en puertos temporales, crea bases de datos de prueba con nombres únicos y las elimina al terminar. Requiere las dependencias instaladas, Node y Vault disponibles en el PATH. No modifica la base de inventario predeterminada.

Para validar fallos controlados entre Orders e Inventory, persistencia y pagos históricos con bases MongoDB temporales:

```powershell
.\.venv\Scripts\python.exe tests/test_recuperacion.py
```

La [auditoría del backend](docs/auditoria-recuperacion.md) vincula los cambios con la evidencia y explica qué mostrar durante el ensayo.

### Evidencia en JSON

Desde `backend`, con MongoDB, Node y Vault disponibles. En un clon de Git, puede asignar `$env:XP9_VERSION_BACKEND = (git rev-parse --short HEAD)` para registrar el commit en los informes:

```powershell
.\.venv\Scripts\python.exe tests/generar_resultados.py
.\.venv\Scripts\python.exe tests/medir_carga.py
```

El primer comando ejecuta ambas suites y guarda las comprobaciones y códigos HTTP en [tests/resultados.json](tests/resultados.json). El segundo inicia su propio entorno, mide catálogo y `resumenPedido` en Gateway y genera [tests/carga-resultados.json](tests/carga-resultados.json) con datos por petición, p95, rendimiento y errores. Ejecute los comandos por separado para evitar que compitan por los recursos locales. La carga usa ráfagas cortas de 5, 10 y 20 solicitudes simultáneas, con una única sesión de prueba, un tiempo de espera HTTP de 10 segundos y un límite de 1.000 peticiones por minuto en ese Gateway de ensayo. Estas mediciones corresponden a un escenario académico local. El script escribe el informe y devuelve código 1 si los objetivos de latencia o errores quedan incumplidos.

Para detener los servicios iniciados manualmente, pulse Ctrl+C en cada terminal. Los límites y el trabajo pendiente están en [docs/pendientes.md](docs/pendientes.md).
