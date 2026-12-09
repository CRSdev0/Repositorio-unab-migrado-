const estadoAdmin = porId("estadoAdmin");
const formularioProducto = porId("formProducto");

function mostrarProducto(producto) {
    const fila = elemento("li", undefined, "list-group-item");
    const texto = producto.nombre + " · " + pesos.format(producto.precio) + " · stock " + producto.stock;
    fila.append(elemento("span", texto, "d-block mb-2"));
    const editar = elemento("button", "Editar", "btn btn-outline-dark me-2");
    editar.addEventListener("click", () => {
        formularioProducto.dataset.id = producto.id;
        for (const campo of ["numero", "nombre", "descripcion", "precio", "imagen", "stock"]) {
            formularioProducto.elements[campo].value = producto[campo];
        }
        formularioProducto.elements.disponible.checked = producto.disponible;
        formularioProducto.elements.stock.disabled = true;
        formularioProducto.elements.nombre.focus();
    });
    const stock = elemento("input", undefined, "form-control d-inline-block w-auto me-2");
    stock.type = "number";
    stock.min = 0;
    stock.max = 1000000;
    stock.value = producto.stock;
    stock.setAttribute("aria-label", "Existencias de " + producto.nombre);
    const ajustar = elemento("button", "Ajustar stock", "btn btn-outline-dark me-2");
    ajustar.addEventListener("click", () => guardarAdmin(async () => {
        if (!stock.value || !stock.checkValidity()) throw new Error("Ingresa un stock entero válido.");
        await api("/api/productos/" + producto.id + "/stock", { metodo: "PATCH", datos: { stock: Number(stock.value) } });
    }, "El stock se actualizó."));
    const borrar = elemento("button", "Eliminar", "btn btn-outline-danger");
    borrar.addEventListener("click", () => {
        if (window.confirm("¿Eliminar " + producto.nombre + "?")) {
            guardarAdmin(() => api("/api/productos/" + producto.id, { metodo: "DELETE" }), "El producto se eliminó.");
        }
    });
    fila.append(editar, stock, ajustar, borrar);
    return fila;
}

async function cargarAdministracion() {
    const productos = await api("/api/admin/productos");
    porId("listaAdminProductos").replaceChildren(...productos.map(mostrarProducto));
    porId("modulosAdmin").hidden = false;
    estadoAdmin.textContent = "";
}

async function guardarAdmin(accion, mensaje) {
    try {
        await accion();
        await cargarAdministracion();
        estadoAdmin.textContent = mensaje;
    } catch (error) { estadoAdmin.textContent = error.message; }
}

function limpiarProducto() {
    formularioProducto.reset();
    delete formularioProducto.dataset.id;
    formularioProducto.elements.stock.disabled = false;
}

porId("nuevoProducto").addEventListener("click", limpiarProducto);
formularioProducto.addEventListener("submit", async (event) => {
    event.preventDefault();
    const id = formularioProducto.dataset.id;
    const datos = Object.fromEntries(new FormData(formularioProducto));
    datos.numero = Number(datos.numero);
    datos.precio = Number(datos.precio);
    datos.disponible = formularioProducto.elements.disponible.checked;
    if (!id) datos.stock = Number(datos.stock);
    await guardarAdmin(async () => {
        await api(id ? "/api/productos/" + id : "/api/productos", { metodo: id ? "PUT" : "POST", datos });
        limpiarProducto();
    }, "El producto se guardó.");
});

porId("formDespacho").addEventListener("submit", (event) => {
    event.preventDefault();
    const id = porId("idDespacho").value.trim();
    const estado = porId("estadoDespacho").value;
    guardarAdmin(() => api("/api/pedidos/" + encodeURIComponent(id) + "/estado", {
        metodo: "PATCH", datos: { estado },
    }), "El estado de despacho se actualizó.");
});

cargarAdministracion().catch((error) => {
    estadoAdmin.textContent = error.estado === 401 ? "Inicia sesión para ingresar a administración." :
        error.estado === 403 ? "La administración requiere un perfil de administrador." : error.message;
});
