#Requires -Version 7.0
param([switch]$Restaurar)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$raiz = Split-Path -Parent $PSScriptRoot
Push-Location $raiz
try {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw 'Docker no está disponible. Abra Docker Desktop con WSL 2 habilitado antes de iniciar la evaluación.'
    }
    docker info --format '{{.ServerVersion}}' | Out-Null
    docker compose version | Out-Null
    New-Item -Path .local -ItemType Directory -Force | Out-Null

    function NuevaClave {
        [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(24)).ToLowerInvariant()
    }

    $ruta = '.local/config.json'
    if (-not (Test-Path -LiteralPath $ruta)) {
        $config = [ordered]@{}
        foreach ($nombre in 'root','auth','inventory','clients','orders','payments','graphql','ordersInventory','paymentsOrders','admin','cliente') {
            $config[$nombre] = NuevaClave
        }
        $config | ConvertTo-Json | Set-Content -LiteralPath $ruta -Encoding utf8NoBOM
    }
    $config = Get-Content -LiteralPath $ruta -Raw | ConvertFrom-Json
    $archivos = @{
        'vault' = @("VAULT_DEV_ROOT_TOKEN_ID=$($config.root)")
        'vault-init' = @("VAULT_TOKEN=$($config.root)", "AUTH_SECRET=$($config.auth)", "CLIENTS_SECRET=$($config.clients)", "INVENTORY_SECRET=$($config.inventory)", "ORDERS_SECRET=$($config.orders)", "PAYMENTS_SECRET=$($config.payments)", "GRAPHQL_SECRET=$($config.graphql)", "ORDERS_INVENTORY_SECRET=$($config.ordersInventory)", "PAYMENTS_ORDERS_SECRET=$($config.paymentsOrders)")
        'auth' = @("AUTH_INTROSPECTION_SECRET=$($config.auth)", 'ADMIN_CORREO=admin-e3@example.invalid', "ADMIN_PASSWORD=$($config.admin)")
        'clients' = @("CLIENTS_INTERNAL_SECRET=$($config.clients)")
        'inventory' = @("INVENTORY_INTERNAL_SECRET=$($config.inventory)", "ORDERS_INVENTORY_SECRET=$($config.ordersInventory)")
        'orders' = @("ORDERS_INTERNAL_SECRET=$($config.orders)", "ORDERS_INVENTORY_SECRET=$($config.ordersInventory)", "PAYMENTS_ORDERS_SECRET=$($config.paymentsOrders)")
        'payments' = @("PAYMENTS_INTERNAL_SECRET=$($config.payments)", "ORDERS_INTERNAL_SECRET=$($config.orders)", "PAYMENTS_ORDERS_SECRET=$($config.paymentsOrders)")
        'graphql' = @("GRAPHQL_INTERNAL_SECRET=$($config.graphql)", "ORDERS_INTERNAL_SECRET=$($config.orders)", "INVENTORY_INTERNAL_SECRET=$($config.inventory)")
    }
    foreach ($nombre in $archivos.Keys) {
        $archivos[$nombre] | Set-Content -LiteralPath ".local/$nombre.env" -Encoding utf8NoBOM
    }

    if ($Restaurar) {
        docker compose down --volumes
    }
    docker compose config --quiet
    docker compose up -d --build --wait --wait-timeout 180
    docker compose run --rm --no-deps datos
    docker compose ps
    Write-Host 'El Asador disponible en http://localhost:8080'
} finally {
    Pop-Location
}
