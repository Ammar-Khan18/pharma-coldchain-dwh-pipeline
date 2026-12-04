# Starts portable Grafana on Windows (WBS 1.3.6). Open http://localhost:3000
# Run from PowerShell:  powershell -ExecutionPolicy Bypass -File scripts\start_grafana.ps1
# Grafana keeps its data and logs in C:\IDA-data\grafana. At every start it gets
# the datasource from this repo (bi\grafana\provisioning\datasources) and loads all
# dashboards straight from bi\grafana\dashboards (folder "IDA Pipeline"), so no
# admin login or import script is needed. The repo's dashboards\ida.yaml stays as
# it is for the Linux install (/var/lib/grafana/dashboards/ida).
param(
    [string]$GrafanaHome = 'C:\IDA-data\grafana\grafana-13.3.1',
    [string]$DataDir = 'C:\IDA-data\grafana'
)

$repo = Split-Path -Parent $PSScriptRoot
$prov = Join-Path $DataDir 'provisioning'
$env:GF_PATHS_DATA = Join-Path $DataDir 'data'
$env:GF_PATHS_LOGS = Join-Path $DataDir 'logs'
$env:GF_PATHS_PLUGINS = Join-Path $DataDir 'plugins'
$env:GF_PATHS_PROVISIONING = $prov
$env:GF_SERVER_HTTP_ADDR = '127.0.0.1'
foreach ($d in $env:GF_PATHS_DATA, $env:GF_PATHS_LOGS, $env:GF_PATHS_PLUGINS,
               "$prov\datasources", "$prov\dashboards", "$prov\plugins", "$prov\alerting") {
    New-Item -ItemType Directory -Force $d | Out-Null
}

# datasource: same file as the Linux install
Copy-Item (Join-Path $repo 'bi\grafana\provisioning\datasources\*.yaml') "$prov\datasources" -Force

# dashboards: file provider pointing at the repo folder
$dash = (Join-Path $repo 'bi\grafana\dashboards') -replace '\\', '/'
@"
apiVersion: 1
providers:
  - name: ida-pipeline
    orgId: 1
    folder: 'IDA Pipeline'
    folderUid: ida-pipeline
    type: file
    disableDeletion: false
    updateIntervalSeconds: 30
    allowUiUpdates: true
    options:
      path: '$dash'
      foldersFromFilesStructure: false
"@ | Set-Content -Encoding ascii "$prov\dashboards\ida.yaml"

& (Join-Path $GrafanaHome 'bin\grafana.exe') server --homepath $GrafanaHome
