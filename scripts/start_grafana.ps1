# Starts portable Grafana on Windows (WBS 1.3.6). Open http://localhost:3000
# Run from PowerShell:  powershell -ExecutionPolicy Bypass -File scripts\start_grafana.ps1
# Grafana keeps its data and logs in C:\IDA-data\grafana and reads the
# datasource definition from this repo (bi\grafana\provisioning).
param(
    [string]$GrafanaHome = 'C:\IDA-data\grafana\grafana-13.3.1',
    [string]$DataDir = 'C:\IDA-data\grafana'
)

$repo = Split-Path -Parent $PSScriptRoot
$env:GF_PATHS_DATA = Join-Path $DataDir 'data'
$env:GF_PATHS_LOGS = Join-Path $DataDir 'logs'
$env:GF_PATHS_PLUGINS = Join-Path $DataDir 'plugins'
$env:GF_PATHS_PROVISIONING = Join-Path $repo 'bi\grafana\provisioning'
$env:GF_SERVER_HTTP_ADDR = '127.0.0.1'
foreach ($d in $env:GF_PATHS_DATA, $env:GF_PATHS_LOGS, $env:GF_PATHS_PLUGINS) {
    New-Item -ItemType Directory -Force $d | Out-Null
}

& (Join-Path $GrafanaHome 'bin\grafana.exe') server --homepath $GrafanaHome
