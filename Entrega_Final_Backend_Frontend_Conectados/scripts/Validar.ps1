#Requires -Version 7.0
param([string]$Prefijo = 'RUN', [string]$Ejecutor = 'Validación local')
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
if ($Prefijo -notmatch '^[A-Z][A-Z0-9-]*$') { throw 'Prefijo inválido' }
$raiz = Split-Path -Parent $PSScriptRoot
Push-Location $raiz
try {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw 'Docker no está disponible. Abra Docker Desktop antes de ejecutar las corridas con contenedores.'
    }
    $env:npm_config_cache = Join-Path $raiz '.local/npm-cache'
    npm --prefix scripts/browser ci --ignore-scripts --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo instalar Playwright' }
    New-Item -Path .local/tmp -ItemType Directory -Force | Out-Null
    $env:TEMP = (Resolve-Path .local/tmp).Path
    $env:TMP = $env:TEMP
    $env:E3_MODE = 'compose'
    $env:E3_BASE = 'http://localhost:8080'
    $env:E3_EJECUTOR = $Ejecutor
    $fallo = $false
    foreach ($corrida in @{ N = '01'; Vista = 'escritorio' }, @{ N = '02'; Vista = 'movil' }) {
        $env:E3_RUN = $Prefijo + $corrida.N
        $env:E3_VIEW = $corrida.Vista
        if (Test-Path -LiteralPath ("evidencia/" + $env:E3_RUN)) { throw 'Use otro prefijo para conservar la corrida anterior' }
        & .\scripts\Iniciar.ps1 -Restaurar
        node scripts/browser/validar.mjs
        if ($LASTEXITCODE -ne 0) { $fallo = $true }
    }
    if ($fallo) { exit 1 }
} finally {
    Pop-Location
}
