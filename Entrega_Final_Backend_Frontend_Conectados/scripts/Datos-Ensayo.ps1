#Requires -Version 7.0
param([switch]$MostrarAcceso)
$ErrorActionPreference = 'Stop'
$raiz = Split-Path -Parent $PSScriptRoot
$config = Get-Content -LiteralPath (Join-Path $raiz '.local/config.json') -Raw | ConvertFrom-Json
$base = 'http://localhost:8080'
$cuenta = @{ correo = 'cliente-e3@example.invalid'; password = $config.cliente }
if ($MostrarAcceso) {
    Write-Output "Correo de ensayo: $($cuenta.correo)"
    Write-Output "Contraseña de ensayo: $($cuenta.password)"
    return
}
$registro = $cuenta.Clone()
$registro.nombre = 'Cliente ficticio E3'
Invoke-RestMethod -Uri "$base/auth/register" -Method Post -ContentType 'application/json' -Body ($registro | ConvertTo-Json) -SkipHttpErrorCheck -StatusCodeVariable codigo | Out-Null
if ($codigo -notin 201,409) { throw "Registro de ensayo: HTTP $codigo" }
Invoke-RestMethod -Uri "$base/auth/login" -Method Post -ContentType 'application/json' -Body ($cuenta | ConvertTo-Json) -SessionVariable sesion | Out-Null
$productos = Invoke-RestMethod -Uri "$base/api/productos"
if (-not $productos.Count) { throw 'El catálogo de ensayo está vacío' }
$plato = $productos | Where-Object nombre -eq 'Bife de Chorizo' | Select-Object -First 1
if (-not $plato) { throw 'Falta Bife de Chorizo en el catálogo de ensayo' }
$datos = @{ direccion_despacho = 'Dirección ficticia de prueba 123'; items = @(@{ product_id = $plato.id; cantidad = 1 }) }
$pedido = Invoke-RestMethod -Uri "$base/api/pedidos" -Method Post -WebSession $sesion -Headers @{ 'Idempotency-Key' = 'e3-ensayo-mis-pedidos-v1' } -ContentType 'application/json' -Body ($datos | ConvertTo-Json -Depth 4)
[pscustomobject]@{ Pedido = $pedido.id; Estado = $pedido.estado; Total = $pedido.total; Correo = $cuenta.correo }
