const estado = porId("estado");
const contenedor = porId("pedidos");
const reintentar = porId("reintentarPedidos");
const queryResumen = "query Resumen($id: ID!) { resumenPedido(id: $id) { id estado total items { nombre cantidad precio_unitario producto { nombre } } } }";

function mostrarErrorSesion(error, destino) {
    destino.textContent = error.estado === 401 ? "Inicia sesión para consultar tus pedidos." : error.message;
    if (error.estado === 401) porId("enlaceIngreso").hidden = false;
}

function agregarAccion(tarjeta, texto, accion, despues = () => {}) {
    const boton = elemento("button", texto, "btn btn-outline-dark me-2 mb-2");
    const respuesta = elemento("div", undefined, "mb-3");
    respuesta.setAttribute("role", "status");
    boton.type = "button";
    boton.addEventListener("click", async () => {
        boton.disabled = true;
        respuesta.textContent = "Consultando…";
        try {
            await accion(respuesta);
            await despues();
        } catch (error) { mostrarErrorSesion(error, respuesta); }
        finally { boton.disabled = false; }
    });
    tarjeta.append(boton, respuesta);
}

function mostrarDetalle(pedido, respuesta) {
    return api("/api/graphql", { metodo: "POST", datos: { query: queryResumen, variables: { id: pedido.id } } }).then((cuerpo) => {
        if (cuerpo.errors?.length) {
            throw new Error("No fue posible obtener el resumen completo. Inténtalo nuevamente.");
        }
        const resumen = cuerpo.data?.resumenPedido;
        if (!resumen) {
            respuesta.textContent = "Pedido no disponible.";
            return;
        }
        const lista = elemento("ul");
        for (const item of resumen.items) {
            const nombre = item.producto?.nombre || item.nombre + " (ya no figura en el catálogo)";
            lista.append(elemento("li", item.cantidad + " × " + nombre + " · " + pesos.format(item.precio_unitario)));
        }
        respuesta.replaceChildren(lista);
    });
}

function tarjetaPedido(pedido) {
    const columna = elemento("div", undefined, "col-12 col-md-6");
    const tarjeta = elemento("article", undefined, "border rounded bg-white p-4 h-100");
    tarjeta.append(elemento("h2", "Pedido " + pedido.id, "h5 text-break"),
        elemento("p", "Fecha: " + new Date(pedido.fecha).toLocaleString("es-CL")),
        elemento("p", "Estado: " + pedido.estado),
        elemento("p", "Total: " + pesos.format(pedido.total), "fw-bold"));
    agregarAccion(tarjeta, "Ver detalle", (respuesta) => mostrarDetalle(pedido, respuesta));
    if (pedido.estado === "PENDIENTE_PAGO") {
        agregarAccion(tarjeta, "Pagar en modo prueba", async () => {
            const pago = await api("/api/pagos", { metodo: "POST", datos: { pedido_id: pedido.id } });
            await cargarPedidos("Pago " + pago.estado + " registrado en modo " + pago.modo + ".");
        });
        agregarAccion(tarjeta, "Cancelar pedido", async () => {
            await api("/api/pedidos/" + pedido.id + "/cancelar", { metodo: "POST" });
            await cargarPedidos("El pedido se canceló.");
        });
    }
    columna.append(tarjeta);
    return columna;
}

async function cargarPedidos(mensaje = "") {
    estado.textContent = "Cargando pedidos…";
    contenedor.replaceChildren();
    porId("enlaceIngreso").hidden = true;
    reintentar.hidden = true;
    try {
        const pedidos = await api("/api/pedidos");
        contenedor.append(...pedidos.map(tarjetaPedido));
        estado.textContent = mensaje || (pedidos.length ? "Estos son tus pedidos:" : "Aún no tienes pedidos.");
    } catch (error) {
        mostrarErrorSesion(error, estado);
        reintentar.hidden = error.estado === 401;
    }
}

reintentar.addEventListener("click", () => cargarPedidos());
porId("cerrarSesion").addEventListener("click", async () => {
    try {
        await api("/auth/logout", { metodo: "POST" });
        window.location.href = "autenticacion.html";
    } catch (error) {
        if (error.estado === 401) window.location.href = "autenticacion.html";
        else estado.textContent = "No fue posible cerrar sesión. Inténtalo nuevamente.";
    }
});

cargarPedidos();
