document.getElementById("formLogin").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const mensaje = document.getElementById("mensajeLogin");
    const boton = form.querySelector("button[type=submit]");
    mensaje.hidden = true;
    boton.disabled = true;
    try {
        const respuesta = await fetch("/auth/login", {
            method: "POST", credentials: "same-origin",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ correo: document.getElementById("correo").value.trim(), password: document.getElementById("contrasena").value })
        });
        if (!respuesta.ok) {
            mensaje.textContent = respuesta.status === 401 ? "Correo o contraseña incorrectos." : "No fue posible iniciar sesión. Inténtalo nuevamente.";
            mensaje.hidden = false;
            return;
        }
        window.location.href = "mis_pedidos.html";
    } catch {
        mensaje.textContent = "No se pudo conectar con el servicio. Inténtalo nuevamente.";
        mensaje.hidden = false;
    } finally { boton.disabled = false; }
});
