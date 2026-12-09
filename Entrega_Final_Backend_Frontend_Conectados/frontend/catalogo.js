const listado = porId("catalogo");
const estadoCatalogo = porId("estadoCatalogo");
const reintentarCatalogo = porId("reintentarCatalogo");

function actualizarContador() {
    porId("badgeCarrito").textContent = leerLocal(claveCarrito, []).reduce((total, item) => total + item.cantidad, 0);
}

function agregarAlCarrito(producto) {
    if (leerLocal(clavePendiente, null)) {
        estadoCatalogo.textContent = "Hay un pedido pendiente de confirmación. Resuélvelo en el carrito.";
        return;
    }
    const carrito = leerLocal(claveCarrito, []);
    const existente = carrito.find((item) => item.id === producto.id);
    if (existente && existente.cantidad >= Math.min(producto.stock, 100)) {
        estadoCatalogo.textContent = "Alcanzaste el stock disponible o el límite por pedido.";
        return;
    }
    if (existente) existente.cantidad++;
    else carrito.push({ id: producto.id, nombre: producto.nombre, precio: producto.precio, cantidad: 1 });
    guardarLocal(claveCarrito, carrito);
    actualizarContador();
    estadoCatalogo.textContent = producto.nombre + " se agregó al carrito.";
}

function tarjetaProducto(producto) {
    const tarjeta = elemento("article", undefined, "card h-100");
    const cuerpo = elemento("div", undefined, "card-body");
    if (producto.imagen?.startsWith("Imagenes/")) {
        const imagen = elemento("img", undefined, "card-img-top");
        imagen.src = producto.imagen;
        imagen.alt = producto.nombre;
        imagen.loading = "lazy";
        tarjeta.append(imagen);
    }
    const boton = elemento("button", "Agregar al carrito", "btn btn-dark");
    boton.type = "button";
    boton.addEventListener("click", () => agregarAlCarrito(producto));
    cuerpo.append(elemento("h2", producto.nombre, "h5"), elemento("p", producto.descripcion),
        elemento("p", pesos.format(producto.precio)), elemento("p", "Disponibles: " + producto.stock), boton);
    tarjeta.append(cuerpo);
    const columna = elemento("div", undefined, "col-12 col-md-6 col-lg-4");
    columna.append(tarjeta);
    return columna;
}

async function cargarCatalogo() {
    listado.replaceChildren();
    estadoCatalogo.textContent = "Cargando catálogo…";
    reintentarCatalogo.hidden = true;
    try {
        const productos = await api("/api/productos");
        listado.append(...productos.map(tarjetaProducto));
        estadoCatalogo.textContent = productos.length ? "Elige un plato." : "Por ahora no hay productos disponibles.";
    } catch {
        estadoCatalogo.textContent = "No fue posible cargar el catálogo. Inténtalo nuevamente.";
        reintentarCatalogo.hidden = false;
    }
}

actualizarContador();
reintentarCatalogo.addEventListener("click", cargarCatalogo);
cargarCatalogo();
