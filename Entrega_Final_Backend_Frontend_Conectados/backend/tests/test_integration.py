"""Comprueba el flujo local con Vault y bases de datos temporales."""
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from pymongo import MongoClient

ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable
VAULT = os.getenv("VAULT_BIN", "vault")
SUFFIX = uuid.uuid4().hex[:12]
DBS = {k: f"el_asador_test_{SUFFIX}_{k}" for k in ("inventory", "identity", "clients", "orders", "payments")}
processes = []
resultados_http = []


def port():
    for _ in range(100):
        candidate = 20000 + secrets.randbelow(20000)
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", candidate))
                return candidate
            except OSError:
                continue
    raise RuntimeError("No se encontró puerto de prueba")


ports = {}
for name in ("vault", "auth", "inventory", "clients", "orders", "payments", "graphql", "gateway"):
    value = port()
    while value in ports.values():
        value = port()
    ports[name] = value
urls = {k: f"http://127.0.0.1:{v}" for k, v in ports.items()}
keys = {k: secrets.token_hex(24) for k in ("root", "auth", "inventory", "clients", "orders", "payments", "graphql", "payments_orders", "orders_inventory")}


def spawn(args, cwd, env):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    log = tempfile.TemporaryFile()
    p = subprocess.Popen(args, cwd=cwd, env=env, stdout=subprocess.DEVNULL, stderr=log, creationflags=flags)
    p.test_log = log
    processes.append(p)
    return p


def wait(url, process, expected=(200,)):
    for _ in range(120):
        if process.poll() is not None:
            process.test_log.seek(0)
            raise RuntimeError(f"El servicio terminó antes de iniciar: {url}\n{process.test_log.read().decode(errors='replace')}")
        try:
            if httpx.get(url, timeout=0.5).status_code in expected:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.15)
    raise RuntimeError(f"El servicio no inició: {url}")


def check(response, expected, label):
    resultados_http.append({
        "caso": label, "esperado": expected, "observado": response.status_code,
        "ok": response.status_code == expected,
    })
    if response.status_code != expected:
        raise AssertionError(f"{label}: esperado {expected}, recibido {response.status_code}: {response.text[:300]}")
    print(label + ": OK", flush=True)
    return response


def iniciar_entorno(*, limite_gateway=None):
    env = os.environ.copy()
    env.update(VAULT_DEV_ROOT_TOKEN_ID=keys["root"], VAULT_DEV_LISTEN_ADDRESS=f"127.0.0.1:{ports['vault']}")
    vault = spawn([VAULT, "server", "-dev", "-dev-no-store-token"], ROOT, env)
    wait(urls["vault"] + "/v1/sys/health", vault)
    data = {"auth_introspection_secret": keys["auth"], **{k + "_secret": keys[k] for k in ("inventory", "clients", "orders", "payments", "graphql")}}
    check(httpx.post(urls["vault"] + "/v1/secret/data/gateway", headers={"X-Vault-Token": keys["root"]}, json={"data": data}), 200, "Configurar Vault")
    vault_api = urls["vault"] + "/v1"
    root_headers = {"X-Vault-Token": keys["root"]}
    policy = (ROOT / "gateway/vault-policy.hcl").read_text(encoding="utf-8")
    check(httpx.put(vault_api + "/sys/policies/acl/el-asador-gateway", headers=root_headers,
                    json={"policy": policy}), 204, "Crear política de solo lectura para gateway")
    token = check(httpx.post(vault_api + "/auth/token/create", headers=root_headers, json={
        "policies": ["el-asador-gateway"], "ttl": "30m", "no_default_policy": True,
    }), 200, "Emitir credencial limitada para gateway").json()["auth"]["client_token"]
    gateway_headers = {"X-Vault-Token": token}
    check(httpx.get(vault_api + "/secret/data/gateway", headers=gateway_headers), 200, "Gateway lee su ruta Vault")
    check(httpx.post(vault_api + "/secret/data/gateway", headers=gateway_headers, json={"data": data}),
          403, "Gateway no puede escribir en Vault")
    check(httpx.post(vault_api + "/secret/data/orders-inventory", headers=root_headers,
                     json={"data": {"orders_inventory_secret": keys["orders_inventory"]}}),
          200, "Guardar secreto de reservas por separado")
    check(httpx.get(vault_api + "/secret/data/orders-inventory", headers=gateway_headers),
          403, "Gateway no puede leer el secreto de reservas")
    check(httpx.post(vault_api + "/secret/data/payments-orders", headers=root_headers,
                     json={"data": {"payments_orders_secret": keys["payments_orders"]}}),
          200, "Guardar secreto de confirmación de pago por separado")
    check(httpx.get(vault_api + "/secret/data/payments-orders", headers=gateway_headers),
          403, "Gateway no puede leer el secreto de confirmación de pago")
    env = os.environ.copy(); env["MONGODB_URI"] = f"mongodb://127.0.0.1:27017/{DBS['inventory']}"
    subprocess.run(["node", "cargar-menu.js"], cwd=ROOT/"graphql", env=env, stdout=subprocess.DEVNULL, check=True)
    env.update(AUTH_INTROSPECTION_SECRET=keys["auth"], AUTH_MONGODB_URI=f"mongodb://127.0.0.1:27017/{DBS['identity']}",
        CLIENTS_MONGODB_URI=f"mongodb://127.0.0.1:27017/{DBS['clients']}", ORDERS_MONGODB_URI=f"mongodb://127.0.0.1:27017/{DBS['orders']}",
        PAYMENTS_MONGODB_URI=f"mongodb://127.0.0.1:27017/{DBS['payments']}", INTERNAL_GATEWAY_SECRET=keys["inventory"],
        INVENTORY_INTERNAL_SECRET=keys["inventory"], ORDERS_INVENTORY_SECRET=keys["orders_inventory"],
        CLIENTS_INTERNAL_SECRET=keys["clients"], ORDERS_INTERNAL_SECRET=keys["orders"],
        PAYMENTS_INTERNAL_SECRET=keys["payments"], PAYMENTS_ORDERS_SECRET=keys["payments_orders"], GRAPHQL_INTERNAL_SECRET=keys["graphql"],
        ADMIN_CORREO="admin@example.invalid", ADMIN_PASSWORD="admin-"+SUFFIX,
        INVENTORY_URL=urls["inventory"], CLIENTS_URL=urls["clients"], ORDERS_URL=urls["orders"], PAYMENTS_URL=urls["payments"],
        AUTH_SERVICE_URL=urls["auth"], GRAPHQL_URL=urls["graphql"], VAULT_ADDR=urls["vault"])
    running = {}
    for name, module, folder in [("auth", "auth_service:app", "services"), ("inventory", "main:app", "services/inventory"),
                                  ("clients", "main:app", "services/clients"), ("orders", "main:app", "services/orders"),
                                  ("payments", "main:app", "services/payments")]:
        proc = spawn([PYTHON, "-m", "uvicorn", module, "--app-dir", str(ROOT/folder), "--host", "127.0.0.1", "--port", str(ports[name])], ROOT, env)
        wait(urls[name] + "/health", proc)
        running[name] = proc
    nodeenv = env.copy(); nodeenv["PORT"] = str(ports["graphql"])
    graph = spawn(["node", "server.js"], ROOT/"graphql", nodeenv); wait(urls["graphql"] + "/graphql", graph, (403,))
    gateway_env = {**env, "VAULT_TOKEN": token}
    if limite_gateway is not None:
        gateway_env["RATE_LIMIT_PER_MINUTE"] = str(limite_gateway)
    gateway = spawn([PYTHON, "-m", "uvicorn", "gateway:app", "--app-dir", str(ROOT/"gateway"), "--host", "127.0.0.1", "--port", str(ports["gateway"])], ROOT, gateway_env)
    wait(urls["gateway"] + "/health", gateway)
    return env, running, vault, data, token


def main():
    env, running, vault, data, token = iniciar_entorno()
    user = httpx.Client(base_url=urls["gateway"], timeout=10); other = httpx.Client(base_url=urls["gateway"], timeout=10); admin = httpx.Client(base_url=urls["gateway"], timeout=10)
    check(user.get('/mis_pedidos.html'), 200, 'Página Mis pedidos servida por gateway')
    check(user.get('/mis_pedidos.js'), 200, 'Script Mis pedidos servido por gateway')
    products = check(user.get('/api/productos?disponible=true'), 200, 'Catálogo público').json(); assert len(products) == 6
    primer_id = products[0]["id"]
    stock_inicial = products[0]["stock"]
    producto_url = f"/api/productos/{primer_id}"
    stock_url = producto_url + "/stock"

    def stock(product_id):
        respuesta = httpx.get(f"{urls['inventory']}/productos/{product_id}",
                             headers={"X-Gateway-Secret": keys["inventory"]})
        respuesta.raise_for_status()
        return respuesta.json()["stock"]

    reserva_privada = f"/internal/productos/{primer_id}/reservas/{primer_id}"
    check(httpx.put(urls["inventory"] + reserva_privada, headers={"X-Gateway-Secret": keys["inventory"]},
                    json={"cantidad": 1}), 403, "Credencial de catálogo no da acceso a las reservas")
    check(user.put("/api" + reserva_privada, json={"cantidad": 1}), 404, "Gateway no publica reservas")
    check(user.get('/api/pedidos'), 401, 'Pedidos requieren sesión')
    check(user.post('/api/graphql',json={'query':'{ __typename }'}), 401, 'GraphQL requiere sesión')
    check(httpx.post(urls['graphql']+'/graphql',json={'query':'{ __typename }'}),403,'GraphQL interno rechaza acceso directo')
    check(user.get('/api/internal/productos'), 404, 'Ruta interna no publicada')
    recuperable = {'correo':'recuperable@example.invalid','password':'password-'+SUFFIX,'nombre':'Perfil de prueba'}
    vault_headers = {'X-Vault-Token': keys['root']}
    bad_data = dict(data); bad_data['clients_secret'] = 'secreto-incorrecto'
    check(httpx.post(urls['vault']+'/v1/secret/data/gateway',headers=vault_headers,json={'data':bad_data}),200,'Simular fallo de clientes')
    check(user.post('/auth/register',json=recuperable),503,'Registro incompleto rechazado')
    check(user.post('/auth/login',json={'correo':recuperable['correo'],'password':recuperable['password']}),401,'Cuenta incompleta no inicia sesión')
    check(httpx.post(urls['vault']+'/v1/secret/data/gateway',headers=vault_headers,json={'data':data}),200,'Restaurar secreto de clientes')
    check(user.post('/auth/register',json=recuperable),201,'Reintentar registro incompleto')
    check(user.post('/auth/login',json={'correo':recuperable['correo'],'password':recuperable['password']}),200,'Cuenta recuperada inicia sesión')
    check(user.post('/auth/logout'),200,'Cerrar sesión de recuperación')
    password = 'cliente-' + SUFFIX
    check(user.post('/auth/register', json={'correo':'cliente@example.invalid','password':password,'nombre':'Cliente de prueba'}), 201, 'Registro')
    check(user.post('/auth/register', json={'correo':'cliente@example.invalid','password':password,'nombre':'Cliente de prueba'}), 409, 'Correo duplicado')
    check(user.post('/auth/login', json={'correo':'cliente@example.invalid','password':'incorrecta'}), 401, 'Contraseña incorrecta')
    login=check(user.post('/auth/login', json={'correo':'cliente@example.invalid','password':password}), 200, 'Login')
    assert 'httponly' in login.headers.get('set-cookie','').lower()
    check(user.get('/api/clientes/me'), 200, 'Perfil propio')
    check(user.post('/api/productos', json={}), 403, 'Cliente no administra catálogo')
    check(user.patch(stock_url, json={"stock": 1}), 403, "Cliente no puede ajustar stock")
    check(other.post('/auth/register', json={'correo':'otro@example.invalid','password':password,'nombre':'Otra persona'}), 201, 'Segundo registro')
    check(other.post('/auth/login', json={'correo':'otro@example.invalid','password':password}), 200, 'Segunda sesión')
    payload={'direccion_despacho':'Dirección de prueba 123','items':[{'product_id':products[0]['id'],'cantidad':2,'precio_unitario':1}]}
    headers={'Idempotency-Key':'test-order-1'}
    order=check(user.post('/api/pedidos',json=payload,headers=headers),201,'Crear pedido').json()
    assert any(p['id'] == order['id'] for p in check(user.get('/api/pedidos'), 200, 'Mis pedidos consulta MongoDB').json())
    assert order['total']==products[0]['precio']*2
    repeat=check(user.post('/api/pedidos',json=payload,headers=headers),201,'Reintento idempotente').json();assert repeat['id']==order['id']
    assert stock(primer_id) == stock_inicial - 2
    print("Una reserva descuenta dos unidades incluso tras reintentar: OK", flush=True)
    changed={**payload,'direccion_despacho':'Otra dirección 456'}
    check(user.post('/api/pedidos',json=changed,headers=headers),409,'Reuso de clave con otros datos')
    check(other.get('/api/pedidos/'+order['id'],headers={'X-Authenticated-User':'falsificado','X-Authenticated-Roles':'admin'}),404,'Cabeceras de identidad falsas ignoradas')
    query={'query':'query($id: ID!) { resumenPedido(id:$id) { id total items { cantidad precio_unitario producto { id nombre } } } }','variables':{'id':order['id']}}
    r=check(user.post('/api/graphql',json=query),200,'GraphQL agrega pedido y producto').json(); assert not r.get('errors'),r; assert r['data']['resumenPedido']['items'][0]['producto']['nombre']==products[0]['nombre']
    r=check(other.post('/api/graphql',json=query),200,'GraphQL consulta ajena').json(); assert r['data']['resumenPedido'] is None
    aliases=' '.join('p'+str(i)+':resumenPedido(id: \"'+order['id']+'\"){ id }' for i in range(101))
    limited=user.post('/api/graphql',json={'query':'{ '+aliases+' }'})
    assert limited.status_code in (200,400) and limited.json().get('errors'), limited.text
    print('Límite de consultas GraphQL: OK',flush=True)
    check(other.post('/api/pagos', json={'pedido_id': order['id']}), 404, "Otro cliente no puede pagar el pedido")
    pago=check(user.post('/api/pagos',json={'pedido_id':order['id']}),201,'Pago de prueba').json();assert pago['modo']=='PRUEBA' and pago['monto']==order['total']
    pago2=check(user.post('/api/pagos',json={'pedido_id':order['id'].upper()}),201,'Pago repetido idempotente').json();assert pago['id']==pago2['id']
    assert check(user.get('/api/pedidos/'+order['id']),200,'Estado de pedido').json()['estado']=='PAGADO'
    check(user.patch('/api/pedidos/'+order['id']+'/estado',json={'estado':'EN_PREPARACION'}),403,'Cliente no cambia estado administrativo')
    check(user.post('/api/pedidos/'+order['id']+'/cancelar'),409,'Pedido pagado no se cancela')
    cancel_order=check(user.post('/api/pedidos',json=payload,headers={'Idempotency-Key':'to-cancel'}),201,'Crear pedido cancelable').json()
    assert check(user.post('/api/pedidos/'+cancel_order['id']+'/cancelar'),200,'Cancelar pedido propio').json()['estado']=='CANCELADO'
    check(user.post('/api/pagos',json={'pedido_id':cancel_order['id']}),409,'Pedido cancelado no admite pago')
    check(admin.post('/auth/login',json={'correo':'admin@example.invalid','password':'admin-'+SUFFIX}),200,'Sesión de administrador')
    check(user.post('/api/pedidos/'+cancel_order['id']+'/cancelar'), 200, "Cancelación repetida idempotente")
    assert stock(primer_id) == stock_inicial - 2
    print("El pago no devuelve stock y la cancelación repetida lo devuelve una sola vez: OK", flush=True)
    check(admin.patch(stock_url, json={"stock": -1}), 422, "Stock negativo rechazado")
    check(admin.patch(stock_url, json={"stock": 1.5}), 422, "Stock fraccionario rechazado")

    segundo_id = products[1]["id"]
    check(admin.patch(f"/api/productos/{segundo_id}/stock", json={"stock": 0}), 200, "Admin marca producto agotado")
    antes_ids = {pedido["id"] for pedido in user.get("/api/pedidos").json()}
    multiples = {**payload, "items": [*payload["items"], {"product_id": segundo_id, "cantidad": 1}]}
    for _ in range(2):
        check(user.post("/api/pedidos", json=multiples, headers={"Idempotency-Key": "compensar"}), 409,
              "Stock insuficiente en el segundo producto")
        assert stock(primer_id) == stock_inicial - 2
    assert {pedido["id"] for pedido in user.get("/api/pedidos").json()} == antes_ids
    print("Compensación devuelve la primera reserva y oculta el pedido fallido: OK", flush=True)
    check(user.get(f"/api/productos/{segundo_id}"), 404, "Producto agotado no aparece en detalle público")
    check(admin.patch(f"/api/productos/{segundo_id}/stock", json={"stock": 1}), 200, "Admin repone una unidad")

    ultima_unidad = {**payload, "items": [{"product_id": segundo_id, "cantidad": 1}]}
    with ThreadPoolExecutor(2) as pool:
        respuestas = list(pool.map(lambda par: par[0].post(
            "/api/pedidos", json=ultima_unidad, headers={"Idempotency-Key": par[1]}
        ), ((user, "carrera-1"), (other, "carrera-2"))))
    assert sorted(r.status_code for r in respuestas) == [201, 409], [r.text for r in respuestas]
    assert stock(segundo_id) == 0
    print("Dos compras concurrentes por la última unidad devuelven 201 y 409: OK", flush=True)
    ganador = next((cliente, r.json()["id"]) for cliente, r in zip((user, other), respuestas) if r.status_code == 201)
    check(ganador[0].post(f"/api/pedidos/{ganador[1]}/cancelar"), 200, "La última unidad se puede liberar")
    assert stock(segundo_id) == 1
    check(admin.patch(f"/api/productos/{segundo_id}/stock", json={"stock": products[1]["stock"]}), 200,
          "Restablecer segundo producto")

    duplicados = {**payload, "items": [{"product_id": primer_id, "cantidad": 1}, *payload["items"]]}
    pedido_doble = check(user.post("/api/pedidos", json=duplicados, headers={"Idempotency-Key": "repetidos"}),
                         201, "Agrupar producto repetido").json()
    assert len(pedido_doble["items"]) == 1 and pedido_doble["items"][0]["cantidad"] == 3
    assert stock(primer_id) == stock_inicial - 5
    check(admin.delete(producto_url), 409, "No se puede borrar un producto con una reserva activa")
    running['inventory'].terminate(); running['inventory'].wait(timeout=10)
    check(user.post(f"/api/pedidos/{pedido_doble['id']}/cancelar"), 503,
          "Cancelar con Inventory caído conserva la liberación pendiente")
    inventory = spawn([PYTHON, "-m", "uvicorn", "main:app", "--app-dir", str(ROOT/"services/inventory"),
                       "--host", "127.0.0.1", "--port", str(ports["inventory"])], ROOT, env)
    wait(urls["inventory"] + "/health", inventory)
    running["inventory"] = inventory
    assert stock(primer_id) == stock_inicial - 5
    print("El stock reservado persiste tras reiniciar Inventory: OK", flush=True)
    check(user.post(f"/api/pedidos/{pedido_doble['id']}/cancelar"), 200, "Reintentar liberación pendiente")
    assert stock(primer_id) == stock_inicial - 2

    pedido_rechazado = check(user.post("/api/pedidos", json=payload, headers={"Idempotency-Key": "pago-rechazado"}),
                            201, "Crear pedido para validar rechazo de pago").json()
    ruta_pago = f"{urls['orders']}/internal/pedidos/{pedido_rechazado['id']}/pago"
    rechazo = {"estado": "PAGO_RECHAZADO", "pago_id": "rechazo-de-prueba"}
    check(httpx.post(ruta_pago, json=rechazo), 403, "Confirmación de pago requiere credencial técnica")
    for _ in range(2):
        resultado = check(httpx.post(ruta_pago, json=rechazo, headers={"X-Service-Secret": keys["payments_orders"]}),
                          200, "Rechazo de pago idempotente").json()
        assert resultado["estado"] == "PAGO_RECHAZADO"
        assert stock(primer_id) == stock_inicial - 2
    check(admin.patch('/api/pedidos/'+order['id']+'/estado',json={'estado':'ENTREGADO'}),409,'Transición inválida de pedido')
    for estado in ('EN_PREPARACION','EN_CAMINO','ENTREGADO'):
        assert check(admin.patch('/api/pedidos/'+order['id']+'/estado',json={'estado':estado}),200,'Estado '+estado).json()['estado']==estado
    updated={k:products[0][k] for k in ('numero','nombre','descripcion','precio','imagen','disponible')};updated['disponible']=False
    producto_actualizado = check(admin.put(producto_url, json={**updated, "stock": 0}), 200, 'Administrar disponibilidad').json()
    assert producto_actualizado["stock"] == stock_inicial - 2
    print("Editar el catálogo conserva el stock: OK", flush=True)
    assert len(check(user.get('/api/productos?disponible=false'),200,'Catálogo público no muestra deshabilitados').json())==5
    check(user.get('/api/productos/'+products[0]['id']),404,'Producto deshabilitado no es público')
    assert len(check(admin.get('/api/admin/productos'),200,'Administración ve productos completos').json())==6
    check(user.post('/api/pedidos',json=payload,headers={'Idempotency-Key':'unavailable'}),409,'Producto no disponible')
    with MongoClient(env["MONGODB_URI"]) as mongo:
        productos = mongo.get_default_database().productos
        productos.update_one({"numero": products[1]["numero"]}, {"$unset": {"stock": ""}})
        for esperados in (1, 0):
            migracion = subprocess.run(["node", "migrar-stock.js"], cwd=ROOT/"graphql", env=env,
                                       capture_output=True, check=True)
            assert migracion.stdout.strip().endswith(str(esperados).encode()), migracion.stdout
        assert productos.find_one({"numero": products[1]["numero"]})["stock"] == 0
        assert stock(primer_id) == stock_inicial - 2
    print("Migración inicializa solo registros sin stock y puede repetirse: OK", flush=True)
    running['auth'].terminate(); running['auth'].wait(timeout=10)
    proc = spawn([PYTHON, '-m', 'uvicorn', 'auth_service:app', '--app-dir', str(ROOT/'services'), '--host', '127.0.0.1', '--port', str(ports['auth'])], ROOT, env)
    wait(urls['auth']+'/health',proc)
    check(user.get('/auth/me'),200,'Sesión persiste tras reiniciar Auth Service')
    check(user.post('/auth/logout'),200,'Cerrar sesión');check(user.get('/auth/me'),401,'Sesión revocada')
    running['inventory'].terminate(); running['inventory'].wait(timeout=10)
    check(other.get('/api/productos'),503,'Inventario no disponible')
    proc.terminate(); proc.wait(timeout=10)
    check(other.get('/auth/me'),503,'Auth Service no disponible')
    vault.terminate(); vault.wait(timeout=10)
    check(other.get('/api/productos'),503,'Vault no disponible')
    for client in (user,other,admin):client.close()


def limpiar_entorno():
    for process in reversed(processes):
        if process.poll() is None:
            process.terminate()
            try: process.wait(timeout=10)
            except subprocess.TimeoutExpired: process.kill(); process.wait()
        process.test_log.close()
    with MongoClient('mongodb://127.0.0.1:27017', serverSelectionTimeoutMS=3000) as client:
        for db in DBS.values(): client.drop_database(db)


if __name__ == '__main__':
    try:
        main()
    finally:
        try:
            limpiar_entorno()
        finally:
            destino = os.getenv("XP9_RESULTADOS_HTTP")
            if destino:
                Path(destino).write_text(json.dumps(resultados_http, ensure_ascii=False), encoding="utf-8")
