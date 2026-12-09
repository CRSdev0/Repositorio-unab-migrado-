porId("formRegistro").addEventListener("submit", async (event) => {
    event.preventDefault();
    const formulario = event.currentTarget;
    const boton = formulario.querySelector("button");
    const estado = porId("estadoRegistro");
    const datos = Object.fromEntries(new FormData(formulario));
    boton.disabled = true;
    estado.textContent = "Registrando cuenta…";
    porId("registroIngreso").hidden = true;
    try {
        await api("/auth/register", { metodo: "POST", datos });
        formulario.reset();
        estado.textContent = "Tu cuenta y perfil se crearon.";
        porId("registroIngreso").hidden = false;
    } catch (error) {
        estado.textContent = error.estado === 409 ? "Ya existe una cuenta con ese correo." : error.message;
    } finally { boton.disabled = false; }
});
