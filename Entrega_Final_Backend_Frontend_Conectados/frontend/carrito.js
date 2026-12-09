const formularioPedido = porId("formPedido");
const crear = porId("btnCrearPedido");
const vaciar = porId("btnLimpiar");
const direccionPedido = porId("direccionPedido");
const estadoCarrito = porId("estadoCarrito");
const contenido = porId("contenidoCarrito");
let enviando = false;

function renderizarCarrito() {
    const carrito = leerLocal(claveCarrito, []);
    const pendiente = leerLocal(clavePendiente, null);
    if (pendiente) direccionPedido.value = pendiente.datos.direccion_despacho;
    contenido.replaceChildren(...carrito.map((item) =>
        elemento("p", item.nombre + " × " + item.cantidad + " · " + pesos.format(item.precio * item.cantidad))));
    if (!carrito.length) contenido.append(elemento("p", "Tu carrito está vacío."));
    porId("montoTotal").textContent = pesos.format(carrito.reduce((total, item) => total + item.precio * item.cantidad, 0));
    direccionPedido.readOnly = Boolean(pendiente) || enviando;
    crear.disabled = enviando || (!carrito.length && !pendiente);
    crear.textContent = pendiente ? "Reintentar pedido" : "Crear pedido";
    vaciar.disabled = enviando || !carrito.length || Boolean(pendiente);
}

vaciar.addEventListener("click", () => {
    localStorage.removeItem(claveCarrito);
    renderizarCarrito();
});

formularioPedido.addEventListener("submit", async (event) => {
    event.preventDefault();
    const carrito = leerLocal(claveCarrito, []);
    let intento = leerLocal(clavePendiente, null);
    if (enviando || (!carrito.length && !intento)) return;
    enviando = true;
    estadoCarrito.textContent = "Confirmando con el servidor…";
    porId("enlaceIngreso").hidden = true;
    renderizarCarrito();
    try {
        const identidad = await api("/auth/me");
        if (intento && intento.usuario !== identidad.user_id) {
            estadoCarrito.textContent = "Vuelve a iniciar sesión con la cuenta que creó el pedido pendiente.";
            return;
        }
        if (!intento) {
            const datos = {
                direccion_despacho: direccionPedido.value.trim(),
                items: carrito.map((item) => ({ product_id: item.id, cantidad: item.cantidad })),
            };
            intento = { clave: crypto.randomUUID(), datos, usuario: identidad.user_id };
            guardarLocal(clavePendiente, intento);
        }
        const pedido = await api("/api/pedidos", {
            metodo: "POST", datos: intento.datos, encabezados: { "Idempotency-Key": intento.clave },
        });
        localStorage.removeItem(clavePendiente);
        localStorage.removeItem(claveCarrito);
        direccionPedido.value = "";
        estadoCarrito.textContent = "Pedido " + pedido.id + " creado. Total confirmado: " + pesos.format(pedido.total) + ".";
        porId("enlacePedidos").hidden = false;
    } catch (error) {
        if ([400, 404, 409, 422].includes(error.estado) || (error.estado === 503 && error.message.includes("Use una clave nueva"))) {
            localStorage.removeItem(clavePendiente);
        }
        porId("enlaceIngreso").hidden = error.estado !== 401;
        estadoCarrito.textContent = error.estado === 401 ? "Inicia sesión para crear el pedido." : error.message;
    } finally {
        enviando = false;
        renderizarCarrito();
    }
});

renderizarCarrito();
