const formularioPerfil = porId("formPerfil");
const estadoPerfil = porId("estadoPerfil");
const camposEdicion = ["nombre", "telefono", "direccion"];
let perfil;

function mostrarPerfil(datos) {
    perfil = datos;
    porId("correoPerfil").textContent = datos.correo;
    for (const campo of camposEdicion) porId(campo).value = datos[campo] ?? "";
    formularioPerfil.hidden = false;
}

function errorPerfil(error) {
    estadoPerfil.textContent = error.estado === 401 ? "Inicia sesión para consultar el perfil." : error.message;
    porId("perfilIngreso").hidden = error.estado !== 401;
    if (error.estado === 401) formularioPerfil.hidden = true;
}

async function cargarPerfil() {
    try {
        mostrarPerfil(await api("/api/clientes/me"));
        estadoPerfil.textContent = "";
    } catch (error) { errorPerfil(error); }
}

formularioPerfil.addEventListener("submit", async (event) => {
    event.preventDefault();
    const boton = formularioPerfil.querySelector("button");
    const datos = Object.fromEntries(["run", "fecha_nacimiento", "sexo", "region", "provincia", "comuna"].map((campo) => [campo, perfil[campo]]));
    for (const campo of camposEdicion) datos[campo] = porId(campo).value.trim();
    boton.disabled = true;
    try {
        await api("/api/clientes/me", { metodo: "PUT", datos });
        mostrarPerfil(await api("/api/clientes/me"));
        estadoPerfil.textContent = "Los cambios se guardaron.";
    } catch (error) { errorPerfil(error); }
    finally { boton.disabled = false; }
});

cargarPerfil();
