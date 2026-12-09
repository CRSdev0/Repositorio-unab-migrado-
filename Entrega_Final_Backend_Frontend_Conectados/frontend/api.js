// Las páginas se sirven en el mismo origen que las rutas de la API.
const porId = (id) => document.getElementById(id);
const pesos = new Intl.NumberFormat("es-CL", { style: "currency", currency: "CLP" });

function elemento(etiqueta, texto, clases) {
    const nodo = document.createElement(etiqueta);
    if (texto !== undefined) nodo.textContent = texto;
    if (clases) nodo.className = clases;
    return nodo;
}

async function api(ruta, { metodo = "GET", datos, encabezados = {} } = {}) {
    let respuesta;
    try {
        respuesta = await fetch(ruta, {
            method: metodo,
            credentials: "same-origin",
            headers: { ...(datos === undefined ? {} : { "Content-Type": "application/json" }), ...encabezados },
            body: datos === undefined ? undefined : JSON.stringify(datos),
        });
    } catch {
        throw new Error("No se pudo conectar. Inténtalo nuevamente.");
    }
    const cuerpo = respuesta.headers.get("content-type")?.includes("application/json") ? await respuesta.json() : null;
    if (!respuesta.ok) {
        const detalle = typeof cuerpo?.detail === "string" ? cuerpo.detail : null;
        const mensaje = detalle || (respuesta.status === 422 ? "Revisa los datos ingresados." : "El servicio no pudo completar la operación.");
        throw Object.assign(new Error(mensaje), { estado: respuesta.status });
    }
    return cuerpo;
}

const claveCarrito = "e3-carrito";
const clavePendiente = "e3-pedido-pendiente";

function leerLocal(clave, defecto) {
    try { return JSON.parse(localStorage.getItem(clave)) ?? defecto; }
    catch { return defecto; }
}

function guardarLocal(clave, datos) {
    localStorage.setItem(clave, JSON.stringify(datos));
}
