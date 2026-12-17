# Starts portable Grafana on Windows (WBS 1.3.6). Open http://localhost:3000
# Run from PowerShell:  powershell -ExecutionPolicy Bypass -File scripts\start_grafana.ps1
# At every start it gets the datasource from this repo
# (bi\grafana\provisioning\datasources) and loads all dashboards straight from
# bi\grafana\dashboards (folder "IDA Pipeline"), so no admin login or import
# script is needed. The repo's dashboards\ida.yaml stays as it is for the
# Linux install (/var/lib/grafana/dashboards/ida).
#
# Grafana itself is NOT in git. Download the portable Windows zip from
# https://grafana.com/grafana/download?platform=windows and extract it
# anywhere. The script auto-discovers it in a few common locations; or pass
# the path explicitly, e.g.:
#   .\scripts\start_grafana.ps1 -GrafanaHome 'D:\tools\grafana-13.3.1'
param(
    [string]$GrafanaHome = '',
    [string]$DataDir = ''
)

$repo = Split-Path -Parent $PSScriptRoot

# ---- resolve GrafanaHome -------------------------------------------------
# Priority: -GrafanaHome param > $env:GRAFANA_HOME > auto-discovery
if (-not $GrafanaHome) { $GrafanaHome = $env:GRAFANA_HOME }

if (-not $GrafanaHome) {
    $candidates = @(
        "$repo\bi\grafana",                     # unzipped next to the dashboards
        "$repo\.local\grafana",                 # dropped inside the repo (gitignored)
        "$HOME\grafana",
        "$HOME\tools\grafana",
        'C:\IDA-data\grafana',
        'D:\IDA-data\grafana',
        'C:\tools\grafana',
        'D:\tools\grafana'
    )
    foreach ($base in $candidates) {
        if (-not (Test-Path $base)) { continue }
        # direct hit: <base>\bin\grafana.exe
        if (Test-Path (Join-Path $base 'bin\grafana.exe')) {
            $GrafanaHome = $base
            break
        }
        # nested: <base>\grafana-*\bin\grafana.exe (e.g. extracted zip)
        $nested = Get-ChildItem -Directory $base -Filter 'grafana-*' -ErrorAction SilentlyContinue |
                  Where-Object { Test-Path (Join-Path $_.FullName 'bin\grafana.exe') } |
                  Sort-Object Name -Descending |
                  Select-Object -First 1
        if ($nested) { $GrafanaHome = $nested.FullName; break }
    }
}

if (-not $GrafanaHome -or -not (Test-Path (Join-Path $GrafanaHome 'bin\grafana.exe'))) {
    Write-Host ""
    Write-Host "ERROR: Grafana binary not found." -ForegroundColor Red
    Write-Host ""
    Write-Host "Download the portable Windows zip:"
    Write-Host "  https://dl.grafana.com/oss/release/grafana-13.3.1.windows-amd64.zip"
    Write-Host ""
    Write-Host "Extract so that one of these ends up existing:"
    Write-Host "  $repo\.local\grafana\bin\grafana.exe   (recommended, kept inside the repo)"
    Write-Host "  C:\IDA-data\grafana\grafana-13.3.1\bin\grafana.exe"
    Write-Host "  $HOME\grafana\bin\grafana.exe"
    Write-Host ""
    Write-Host "Or run the script with an explicit path:"
    Write-Host "  .\scripts\start_grafana.ps1 -GrafanaHome 'D:\path\to\grafana-13.3.1'"
    exit 1
}

Write-Host "Using Grafana at: $GrafanaHome" -ForegroundColor Green

# ---- resolve DataDir -----------------------------------------------------
# Default: sibling of GrafanaHome, so everything stays together wherever the user put it.
if (-not $DataDir) { $DataDir = $env:GRAFANA_DATA_DIR }
if (-not $DataDir) { $DataDir = Join-Path (Split-Path -Parent $GrafanaHome) 'grafana-data' }

Write-Host "Using data dir: $DataDir" -ForegroundColor Green

$prov = Join-Path $DataDir 'provisioning'
$env:GF_PATHS_DATA = Join-Path $DataDir 'data'
$env:GF_PATHS_LOGS = Join-Path $DataDir 'logs'
$env:GF_PATHS_PLUGINS = Join-Path $DataDir 'plugins'
$env:GF_PATHS_PROVISIONING = $prov
$env:GF_SERVER_HTTP_ADDR = '127.0.0.1'

# bi_reader password for the provisioned datasource. The YAML uses the
# ${IDA_BI_PASSWORD} placeholder, which Grafana expands from its own
# environment. Require it: refusing here beats starting Grafana with a blank
# password and watching every panel say "db query error".
if (-not $env:IDA_BI_PASSWORD) {
    Write-Host ""
    Write-Host "ERROR: IDA_BI_PASSWORD is not set." -ForegroundColor Red
    Write-Host "Set it (and optionally IDA_PG_PASSWORD for the pipeline) in your"
    Write-Host "PowerShell profile before running this script, e.g.:"
    Write-Host "  `$env:IDA_BI_PASSWORD = '<bi_reader password>'"
    Write-Host "See config\pg_dsn.example for the full list of variables."
    exit 1
}
foreach ($d in $env:GF_PATHS_DATA, $env:GF_PATHS_LOGS, $env:GF_PATHS_PLUGINS,
               "$prov\datasources", "$prov\dashboards", "$prov\plugins", "$prov\alerting") {
    New-Item -ItemType Directory -Force $d | Out-Null
}

# datasource: same file as the Linux install, but with 127.0.0.1 instead of localhost.
# On Windows "localhost" resolves to ::1 first; WSL often forwards only IPv4, so Grafana
# gets "connection refused" on ::1 and does not fall back -> every panel says "No data".
Get-ChildItem (Join-Path $repo 'bi\grafana\provisioning\datasources\*.yaml') | ForEach-Object {
    (Get-Content $_.FullName -Raw) -replace 'localhost:5432', '127.0.0.1:5432' |
        Set-Content -Encoding ascii (Join-Path "$prov\datasources" $_.Name)
}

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
