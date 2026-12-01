$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
try {
    & (Join-Path $PSScriptRoot 'bootstrap.ps1')
} catch {
    # Python may not exist yet. Publish a fresh, bounded result without exception text.
    $template = Join-Path $PSScriptRoot 'scripts/windows-bootstrap-failure.json'
    $reportDir = Join-Path $PSScriptRoot '.cache/windows-check'
    New-Item -ItemType Directory -Force $reportDir | Out-Null
    $report = Join-Path $reportDir 'report.json'
    $temporary = Join-Path $reportDir ('report.' + [Guid]::NewGuid().ToString('N') + '.tmp')
    try {
        [System.IO.File]::WriteAllText($temporary, (Get-Content -LiteralPath $template -Raw),
                                        [System.Text.UTF8Encoding]::new($false))
        if (Test-Path -LiteralPath $report) {
            [System.IO.File]::Replace($temporary, $report, $null)
        } else {
            [System.IO.File]::Move($temporary, $report)
        }
    } finally {
        if (Test-Path $temporary) { Remove-Item -LiteralPath $temporary -Force }
    }
    [Console]::Error.WriteLine('Host tool preparation failed. See .cache/windows-check/report.json; check network and pinned tool artifacts.')
    exit 2
}
. (Join-Path $PSScriptRoot 'scripts/toolchain.ps1')
$tools = Join-Path $PSScriptRoot '.cache/host-tools'
$pythonPath = Get-B71ToolPath $PSScriptRoot 'python' 'win-x64'
$uvPath = Get-B71ToolPath $PSScriptRoot 'uv' 'win-x64'
$nodeDir = Split-Path (Get-B71ToolPath $PSScriptRoot 'node' 'win-x64')
if (-not $env:B71_NODE -and (Test-Path (Join-Path $nodeDir 'node.exe'))) { $env:B71_NODE = Join-Path $nodeDir 'node.exe' }
if (-not $env:B71_NPM -and $env:B71_NODE -and (Test-Path (Join-Path (Split-Path $env:B71_NODE) 'npm.cmd'))) {
    $env:B71_NPM = Join-Path (Split-Path $env:B71_NODE) 'npm.cmd'
}
if (-not $env:B71_PYTHON -and (Test-Path $pythonPath)) {
    $env:B71_PYTHON = $pythonPath
}
if (-not $env:B71_UV -and (Test-Path $uvPath)) { $env:B71_UV = $uvPath }
if ($env:B71_NODE) { $env:PATH = "$(Split-Path $env:B71_NODE);$env:PATH" }
if (-not $env:UV_CACHE_DIR) { $env:UV_CACHE_DIR = Join-Path $tools 'uv-cache' }
if ($env:B71_PYTHON) {
    & $env:B71_PYTHON scripts/windows_check.py
} else {
    $pythonMinor = ((Get-B71Version $PSScriptRoot 'python') -split '\.')[0..1] -join '.'
    & py "-$pythonMinor" scripts/windows_check.py
}
exit $LASTEXITCODE
