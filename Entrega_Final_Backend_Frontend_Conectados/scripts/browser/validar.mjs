import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { execFileSync, spawnSync } from "node:child_process";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import { chromium } from "playwright";

const base = new URL(process.env.E3_BASE || "http://localhost:8080");
if (!["localhost", "127.0.0.1"].includes(base.hostname)) throw new Error("Use solo la instancia local de ensayo");
const id = process.env.E3_RUN || "RUN01";
if (!/^[A-Z][A-Z0-9-]+$/.test(id)) throw new Error("Identificador de corrida inválido");
const modo = process.env.E3_MODE || "compose";
const movil = process.env.E3_VIEW === "movil";
const viewport = movil ? { width: 390, height: 844 } : { width: 1440, height: 900 };
const salida = resolve("evidencia", id);
await mkdir(salida, { recursive: true });
const inicio = new Date().toISOString();
const version = (await readFile(resolve("VERSION"), "utf8")).trim();
assert.match(version, /^[a-f0-9]{7,40}$/);
const browser = await chromium.launch({ channel: "msedge" });
const context = await browser.newContext({ viewport, isMobile: movil, hasTouch: movil });
const page = await context.newPage();
page.setDefaultTimeout(8000);
const resultados = [];
const solicitudes = [];
const persistencia = [];
const sufijo = randomUUID().slice(0, 10);
const cuenta = { correo: "cliente-" + sufijo + "@example.invalid", password: randomUUID(), nombre: "Cliente de ensayo" };
const otraCuenta = { correo: "otro-" + sufijo + "@example.invalid", password: randomUUID(), nombre: "Segundo cliente de ensayo" };
let pedido;
let guardado;
let producto;
let perfil;
let idSolicitud;
const query = "query Resumen($id: ID!) { resumenPedido(id: $id) { id estado total items { cantidad producto { nombre } } } }";

function comando(binario, argumentos) {
    return execFileSync(binario, argumentos, { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], timeout: 90000 });
}

function docker(...argumentos) { return comando("docker", ["compose", ...argumentos]); }

function trazaCompose(idSolicitud) {
    assert.match(idSolicitud, /^[a-f0-9]{32}$/);
    const logs = spawnSync("docker", ["compose", "logs", "--timestamps", "--no-color", "--since", "15m", "gateway", "auth", "orders"],
        { encoding: "utf8", timeout: 15000 });
    assert.equal(logs.status, 0, "No se pudieron leer los logs de Compose");
    return (logs.stdout + "\n" + logs.stderr).split(/\r?\n/).filter((linea) => linea.includes(idSolicitud));
}

function pedidoMongo(pedidoId) {
    assert.match(pedidoId, /^[a-f0-9]{24}$/);
    const consulta = "const p=db.getSiblingDB('el_asador_orders').pedidos.findOne({_id:ObjectId('" + pedidoId + "')},{estado:1,total:1}); print(JSON.stringify({id:p._id.toString(),estado:p.estado,total:p.total}))";
    return JSON.parse(docker("exec", "-T", "mongodb", "mongosh", "--quiet", "--eval", consulta));
}

async function registrarContenedores() {
    const salidaPs = docker("ps", "--format", "json").trim();
    const filas = salidaPs.startsWith("[") ? JSON.parse(salidaPs) : salidaPs.split(/\r?\n/).filter(Boolean).map((linea) => JSON.parse(linea));
    const servicios = filas.map(({ Service, State, Health, Publishers }) => ({
        servicio: Service, estado: State, salud: Health,
        puertos_publicados: (Publishers || []).map(({ PublishedPort }) => PublishedPort).filter(Boolean),
    }));
    for (const nombre of ["frontend", "gateway", "auth", "orders", "mongodb"]) {
        assert.ok(servicios.some((servicio) => servicio.servicio === nombre && servicio.estado === "running"), nombre + " no está en ejecución");
    }
    await writeFile(resolve(salida, "E00-contenedores.json"), JSON.stringify(servicios, null, 2) + "\n");
}

async function captura(codigo, tab = page) {
    await tab.screenshot({ path: resolve(salida, codigo + ".png"), animations: "disabled", fullPage: true });
}

function anotar(codigo, metodo, ruta, estado, idSolicitud, valores = {}) {
    solicitudes.push({ prueba: codigo, metodo, ruta, estado, idSolicitud, valores });
}

async function caso(codigo, esperado, ejercicio, requisito = true) {
    if (!requisito) {
        resultados.push({ prueba: codigo, esperado, estado: "bloqueada", observado: "Prerrequisito de la prueba no disponible en esta corrida." });
        return;
    }
    try {
        const observado = await ejercicio();
        resultados.push({ prueba: codigo, esperado, estado: "aprobada", observado });
    } catch (error) {
        resultados.push({ prueba: codigo, esperado, estado: "fallida", observado: String(error.message).split("\n")[0] });
    }
}

async function navegador(tab, ruta, metodo = "GET", datos, headers = {}) {
    return tab.evaluate(async ({ ruta, metodo, datos, headers }) => {
        const respuesta = await fetch(ruta, {
            method: metodo, credentials: "same-origin", body: datos === undefined ? undefined : JSON.stringify(datos),
            headers: { ...(datos === undefined ? {} : { "Content-Type": "application/json" }), ...headers },
        });
        const json = respuesta.headers.get("content-type")?.includes("application/json");
        return { estado: respuesta.status, id: respuesta.headers.get("x-request-id"), datos: json ? await respuesta.json() : null };
    }, { ruta, metodo, datos, headers });
}

async function iniciar(tab, usuario) {
    await tab.goto(new URL("/autenticacion.html", base).href);
    await tab.locator("#correo").fill(usuario.correo);
    await tab.locator("#contrasena").fill(usuario.password);
    await Promise.all([tab.waitForURL("**/mis_pedidos.html"), tab.locator("#formLogin button[type=submit]").click()]);
}

try {
    if (modo === "compose") await registrarContenedores();

    await caso("P01", "La página muestra el catálogo persistido en Inventory.", async () => {
        const espera = page.waitForResponse((r) => r.url().endsWith("/api/productos"));
        await page.goto(new URL("/productos.html", base).href);
        const respuesta = await espera;
        assert.equal(respuesta.status(), 200);
        const catalogo = await respuesta.json();
        producto = catalogo.find((item) => item.nombre === "Bife de Chorizo");
        assert.ok(producto && producto.stock > 0);
        await page.getByRole("heading", { name: producto.nombre, exact: true }).waitFor();
        anotar("P01", "GET", "/api/productos", 200, respuesta.headers()["x-request-id"], { producto: producto.nombre, stock: producto.stock });
        await captura("E01-P01");
        return producto.nombre + " visible, stock " + producto.stock;
    });

    await caso("P02", "Ante una caída de Inventory, la página informa el fallo y vuelve a cargar tras recuperar el servicio.", async () => {
        docker("stop", "inventory");
        try {
            const espera = page.waitForResponse((r) => r.url().endsWith("/api/productos"));
            await page.reload();
            const respuesta = await espera;
            assert.equal(respuesta.status(), 503);
            await page.getByText("No fue posible cargar el catálogo.", { exact: false }).waitFor();
            await captura("E07-P02-fallo");
        } finally {
            docker("up", "-d", "--wait", "inventory");
        }
        await page.getByRole("button", { name: "Reintentar", exact: true }).click();
        await page.getByRole("heading", { name: "Bife de Chorizo", exact: true }).waitFor();
        return "HTTP 503 y catálogo visible tras recuperar Inventory.";
    }, modo === "compose" && Boolean(producto));

    await caso("P03", "El registro y el inicio crean acceso a un perfil real en Clients.", async () => {
        await page.goto(new URL("/crear_usuario.html", base).href);
        await page.locator("#nombre").fill(cuenta.nombre);
        await page.locator("#email").fill(cuenta.correo);
        await page.locator("#password").fill(cuenta.password);
        await page.getByRole("button", { name: "Crear cuenta" }).click();
        await page.getByText("Tu cuenta y perfil se crearon.").waitFor();
        await iniciar(page, cuenta);
        await page.getByRole("link", { name: "Mi perfil" }).click();
        await page.locator("#formPerfil").waitFor();
        assert.equal(await page.locator("#nombre").inputValue(), cuenta.nombre);
        await page.locator("#telefono").fill("5550101");
        await page.getByRole("button", { name: "Guardar cambios" }).click();
        await page.getByText("Los cambios se guardaron.").waitFor();
        await page.reload();
        await page.locator("#formPerfil").waitFor();
        assert.equal(await page.locator("#telefono").inputValue(), "5550101");
        perfil = await navegador(page, "/api/clientes/me");
        assert.equal(perfil.estado, 200);
        anotar("P03", "GET", "/api/clientes/me", perfil.estado, perfil.id, { nombre: perfil.datos.nombre, telefono: perfil.datos.telefono });
        await captura("E03-P03");
        return "El dato del perfil sigue visible tras recargar.";
    });

    await caso("P04", "Crear pedido desde el carrito reserva stock y repetir la misma operación no lo duplica.", async () => {
        await page.goto(new URL("/productos.html", base).href);
        await page.getByRole("article").filter({ hasText: producto.nombre }).getByRole("button", { name: "Agregar al carrito" }).click();
        await page.goto(new URL("/carrito.html", base).href);
        await page.locator("#direccionPedido").fill("Dirección ficticia 123");
        const espera = page.waitForResponse((r) => r.url().endsWith("/api/pedidos") && r.request().method() === "POST");
        await page.getByRole("button", { name: "Crear pedido", exact: true }).click();
        const respuesta = await espera;
        assert.equal(respuesta.status(), 201);
        pedido = await respuesta.json();
        guardado = { datos: respuesta.request().postDataJSON(), clave: respuesta.request().headers()["idempotency-key"] };
        assert.ok(guardado.clave);
        await page.getByRole("link", { name: "Ir a Mis pedidos" }).waitFor();
        const repetido = await navegador(page, "/api/pedidos", "POST", guardado.datos, { "Idempotency-Key": guardado.clave });
        assert.equal(repetido.datos.id, pedido.id);
        const inventario = await navegador(page, "/api/productos/" + producto.id);
        assert.equal(inventario.datos.stock, producto.stock - 1);
        anotar("P04", "POST", "/api/pedidos", 201, respuesta.headers()["x-request-id"], { pedido: pedido.id, total: pedido.total, stock: inventario.datos.stock });
        await captura("E02-P04");
        return "HTTP 201. El mismo ID vuelve con la misma clave y el stock baja una vez.";
    }, Boolean(producto && perfil));

    await caso("P05", "Una cantidad superior al stock devuelve 409 y conserva las unidades.", async () => {
        const antes = await navegador(page, "/api/productos/" + producto.id);
        const datos = { ...guardado.datos, items: [{ product_id: producto.id, cantidad: antes.datos.stock + 1 }] };
        const rechazo = await navegador(page, "/api/pedidos", "POST", datos, { "Idempotency-Key": randomUUID() });
        assert.equal(rechazo.estado, 409);
        const despues = await navegador(page, "/api/productos/" + producto.id);
        assert.equal(despues.datos.stock, antes.datos.stock);
        anotar("P05", "POST", "/api/pedidos", 409, rechazo.id, { stock: despues.datos.stock });
        return "Stock insuficiente HTTP 409; stock preservado.";
    }, Boolean(pedido));

    await caso("P06", "El pago simulado confirma el pedido, preserva el total y puede corroborarse tras recargar.", async () => {
        await page.goto(new URL("/mis_pedidos.html", base).href);
        const tarjeta = page.getByRole("article").filter({ hasText: pedido.id });
        const espera = page.waitForResponse((r) => r.url().endsWith("/api/pagos") && r.request().method() === "POST");
        await tarjeta.getByRole("button", { name: "Pagar en modo prueba" }).click();
        const respuesta = await espera;
        assert.equal(respuesta.status(), 201);
        const pago = await respuesta.json();
        assert.equal(pago.modo, "PRUEBA");
        assert.equal(pago.monto, pedido.total);
        await page.getByText("Pago APROBADO registrado en modo PRUEBA.").waitFor();
        await page.reload();
        await tarjeta.getByText("Estado: PAGADO", { exact: true }).waitFor();
        if (modo === "compose") {
            const registro = pedidoMongo(pedido.id);
            assert.equal(registro.estado, "PAGADO");
            assert.equal(registro.total, pedido.total);
            persistencia.push({ prueba: "P06", fuente: "Contenedor MongoDB", registro });
        }
        anotar("P06", "POST", "/api/pagos", 201, respuesta.headers()["x-request-id"], { pago: pago.id, modo: pago.modo, estado: pago.estado });
        await captura("E02-P06");
        return "Pago simulado aprobado y pedido PAGADO tras recargar.";
    }, Boolean(pedido));

    await caso("P07", "La solicitud de Mis pedidos se vincula con el pedido mostrado mediante X-Request-ID.", async () => {
        const espera = page.waitForResponse((r) => r.url().endsWith("/api/pedidos") && r.request().method() === "GET");
        await page.goto(new URL("/mis_pedidos.html", base).href);
        const respuesta = await espera;
        assert.equal(respuesta.status(), 200);
        idSolicitud = respuesta.headers()["x-request-id"];
        assert.match(idSolicitud, /^[a-f0-9]{32}$/);
        const registro = (await respuesta.json()).find((item) => item.id === pedido.id);
        assert.equal(registro.total, pedido.total);
        await page.getByRole("heading", { name: "Pedido " + pedido.id }).waitFor();
        anotar("P07", "GET", "/api/pedidos", 200, idSolicitud, { pedido: pedido.id, total: registro.total, estado: registro.estado });
        if (modo === "compose") {
            const logs = trazaCompose(idSolicitud);
            for (const esperado of ["validando sesión", "Validación de sesión aceptada", "Enrutando solicitud a orders", "Secreto interno aceptado", "Consulta MongoDB completada"]) {
                assert.ok(logs.some((linea) => linea.includes(esperado)), esperado);
            }
            await writeFile(resolve(salida, "E04-P07-traza.txt"), logs.join("\n") + "\n");
            const guardado = pedidoMongo(registro.id);
            assert.deepEqual(guardado, { id: registro.id, estado: registro.estado, total: registro.total });
            persistencia.push({ prueba: "P07", fuente: "Contenedor MongoDB", idSolicitud, registro: guardado });
        }
        await captura("E03-P07");
        return "HTTP 200, identificador correlacionable y pedido visible.";
    }, Boolean(pedido));

    await caso("P08", "GraphQL combina el pedido propio e Inventory y rechaza consultas fuera de límite.", async () => {
        const espera = page.waitForResponse((r) => r.url().endsWith("/api/graphql"));
        await page.getByRole("article").filter({ hasText: pedido.id }).getByRole("button", { name: "Ver detalle" }).click();
        const respuesta = await espera;
        const resultado = await respuesta.json();
        assert.equal(resultado.data.resumenPedido.items[0].producto.nombre, producto.nombre);
        await page.getByText("1 × " + producto.nombre, { exact: false }).waitFor();
        await captura("E06-P08");
        const limite = "{ " + Array.from({ length: 101 }, (_, i) => "f" + i + ": __typename").join(" ") + " }";
        const rechazo = await navegador(page, "/api/graphql", "POST", { query: limite });
        assert.ok(rechazo.datos.errors.some((error) => error.message.includes("demasiado extensa")));
        anotar("P08", "POST", "/api/graphql", respuesta.status(), respuesta.headers()["x-request-id"], { pedido: pedido.id, producto: producto.nombre, limiteRechazado: true });
        return "Agregación visible. El límite configurado rechaza 101 campos.";
    }, Boolean(pedido));

    await caso("P09", "El cliente ajeno no ve el pedido y recibe 403 en administración.", async () => {
        const ajeno = await browser.newContext({ viewport, isMobile: movil, hasTouch: movil });
        try {
            const tab = await ajeno.newPage();
            await tab.goto(base.href);
            assert.equal((await navegador(tab, "/auth/register", "POST", otraCuenta)).estado, 201);
            await iniciar(tab, otraCuenta);
            const directo = await navegador(tab, "/api/pedidos/" + pedido.id);
            assert.equal(directo.estado, 404);
            const agregado = await navegador(tab, "/api/graphql", "POST", { query, variables: { id: pedido.id } });
            assert.equal(agregado.datos.data.resumenPedido, null);
            const espera = tab.waitForResponse((r) => r.url().endsWith("/api/admin/productos"));
            await tab.goto(new URL("/administracion.html", base).href);
            const admin = await espera;
            assert.equal(admin.status(), 403);
            await tab.getByText("La administración requiere un perfil de administrador.").waitFor();
            await captura("E03-P09", tab);
            return "Pedido ajeno 404, GraphQL null y la interfaz de administración responde 403.";
        } finally { await ajeno.close(); }
    }, Boolean(pedido));

    await caso("P10", "La sesión vencida devuelve 401 y la pantalla no presenta datos.", async () => {
        const usuario = perfil.datos.user_id;
        assert.match(usuario, /^[a-f0-9]{24}$/);
        const datos = "db.getSiblingDB('el_asador_identity').sesiones.updateMany({user_id:'" + usuario + "'},{$set:{expires_at:new Date(0)}})";
        if (modo === "compose") docker("exec", "-T", "mongodb", "mongosh", "--quiet", "--eval", datos);
        else comando(process.env.E3_PYTHON, ["scripts/Caducar-Ensayo.py", process.env.E3_NATIVE_IDENTIDAD, usuario]);
        const espera = page.waitForResponse((r) => r.url().endsWith("/api/pedidos"));
        await page.goto(new URL("/mis_pedidos.html", base).href);
        const respuesta = await espera;
        assert.equal(respuesta.status(), 401);
        await page.getByText("Inicia sesión para consultar tus pedidos.").waitFor();
        assert.equal(await page.getByRole("article").count(), 0);
        anotar("P10", "GET", "/api/pedidos", 401, respuesta.headers()["x-request-id"]);
        return "Sesión vencida, HTTP 401 y pantalla sin pedidos.";
    }, Boolean(perfil && (modo === "compose" || process.env.E3_NATIVE_IDENTIDAD)));

    await caso("P11", "La visita sin sesión devuelve 401 y no muestra pedidos.", async () => {
        await context.clearCookies();
        const espera = page.waitForResponse((r) => r.url().endsWith("/api/pedidos"));
        await page.goto(new URL("/mis_pedidos.html", base).href);
        const respuesta = await espera;
        assert.equal(respuesta.status(), 401);
        await page.getByText("Inicia sesión para consultar tus pedidos.").waitFor();
        assert.equal(await page.getByRole("article").count(), 0);
        const idRechazo = respuesta.headers()["x-request-id"];
        anotar("P11", "GET", "/api/pedidos", 401, idRechazo);
        if (modo === "compose") {
            const traza = trazaCompose(idRechazo);
            assert.ok(traza.some((linea) => linea.includes("Acceso rechazado: falta sesión")));
            assert.ok(!traza.some((linea) => linea.includes("Enrutando solicitud a orders")));
            await writeFile(resolve(salida, "E04-P11-traza.txt"), traza.join("\n") + "\n");
        }
        await captura("E03-P11");
        return "HTTP 401; se muestra el enlace para iniciar sesión.";
    });

    await caso("P12", "El detalle GraphQL de un pedido no se presenta como completo ante la caída de Inventory.", async () => {
        await iniciar(page, cuenta);
        docker("stop", "inventory");
        try {
            await page.getByRole("article").filter({ hasText: pedido.id }).getByRole("button", { name: "Ver detalle" }).click();
            await page.getByText("No fue posible obtener el resumen completo.", { exact: false }).waitFor();
            await captura("E07-P12");
        } finally {
            docker("up", "-d", "--wait", "inventory");
        }
        await page.getByRole("article").filter({ hasText: pedido.id }).getByRole("button", { name: "Ver detalle" }).click();
        await page.getByText("1 × " + producto.nombre, { exact: false }).waitFor();
        return "Se muestra el fallo y el detalle vuelve a cargar después de restaurar Inventory.";
    }, modo === "compose" && Boolean(pedido));

    await caso("P13", "Cancelar un pedido pendiente devuelve el stock reservado una sola vez.", async () => {
        await iniciar(page, cuenta);
        const stockAntes = (await navegador(page, "/api/productos/" + producto.id)).datos.stock;
        await page.goto(new URL("/productos.html", base).href);
        await page.getByRole("article").filter({ hasText: producto.nombre }).getByRole("button", { name: "Agregar al carrito" }).click();
        await page.goto(new URL("/carrito.html", base).href);
        await page.locator("#direccionPedido").fill("Dirección ficticia 456");
        const espera = page.waitForResponse((r) => r.url().endsWith("/api/pedidos") && r.request().method() === "POST");
        await page.getByRole("button", { name: "Crear pedido", exact: true }).click();
        const nuevo = await (await espera).json();
        assert.ok(nuevo.id);
        await page.getByRole("link", { name: "Ir a Mis pedidos" }).click();
        const tarjeta = page.getByRole("article").filter({ hasText: nuevo.id });
        await tarjeta.getByRole("button", { name: "Cancelar pedido" }).click();
        await tarjeta.getByText("Estado: CANCELADO", { exact: true }).waitFor();
        const repeticion = await navegador(page, "/api/pedidos/" + nuevo.id + "/cancelar", "POST");
        assert.equal(repeticion.estado, 200);
        assert.equal((await navegador(page, "/api/productos/" + producto.id)).datos.stock, stockAntes);
        await captura("E02-P13");
        return "Pedido CANCELADO. El stock se restituye y permanece igual tras repetir el pedido de cancelación.";
    }, Boolean(pedido));
} finally {
    await browser.close();
    await writeFile(resolve(salida, "resultados.json"), JSON.stringify({
        corrida: id, version, modo, ejecutor: process.env.E3_EJECUTOR || "Sesión local de validación",
        inicio_utc: inicio, termino_utc: new Date().toISOString(), navegador: "Edge " + browser.version(), viewport,
        emulacion_movil: movil, resultados, solicitudes, persistencia,
    }, null, 2) + "\n");
    console.log(id + ": " + resultados.map((r) => r.prueba + "=" + r.estado).join(", "));
    if (resultados.some((r) => r.estado === "fallida")) process.exitCode = 1;
}
