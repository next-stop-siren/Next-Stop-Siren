$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if ($args.Count -gt 0 -and $args[0] -eq 'setup') { & (Join-Path $PSScriptRoot 'bootstrap.ps1') }
if ($args.Count -gt 0 -and $args[0] -eq 'frontend-setup') { & (Join-Path $PSScriptRoot 'bootstrap.ps1') -FrontendOnly }
. (Join-Path $PSScriptRoot 'scripts/toolchain.ps1')
$tools = Join-Path $PSScriptRoot '.cache/host-tools'
$pythonPath = Get-B71ToolPath $PSScriptRoot 'python' 'win-x64'
$uvPath = Get-B71ToolPath $PSScriptRoot 'uv' 'win-x64'
$nodeDir = Split-Path (Get-B71ToolPath $PSScriptRoot 'node' 'win-x64')
if (-not $env:B71_NODE -and (Test-Path (Join-Path $nodeDir 'node.exe'))) { $env:B71_NODE = Join-Path $nodeDir 'node.exe' }
if (-not $env:B71_NPM -and $env:B71_NODE -and (Test-Path (Join-Path (Split-Path $env:B71_NODE) 'npm.cmd'))) {
    $env:B71_NPM = Join-Path (Split-Path $env:B71_NODE) 'npm.cmd'
}
# Route frontend commands before resolving Python or backend tools.
if ($args.Count -gt 0 -and $args[0] -like 'frontend-*') {
    $nodeCommand = if ($env:B71_NODE) { $env:B71_NODE } else { 'node' }
    & $nodeCommand scripts/frontend.mjs @args
    exit $LASTEXITCODE
}
if (-not $env:B71_PYTHON -and (Test-Path $pythonPath)) {
    $env:B71_PYTHON = $pythonPath
}
if (-not $env:B71_UV -and (Test-Path $uvPath)) {
    $env:B71_UV = $uvPath
}
if ($env:B71_NODE) { $env:PATH = "$(Split-Path $env:B71_NODE);$env:PATH" }
if (-not $env:UV_CACHE_DIR) { $env:UV_CACHE_DIR = Join-Path $tools 'uv-cache' }
if ($env:B71_PYTHON) {
    & $env:B71_PYTHON scripts/local.py @args
} else {
    $pythonMinor = ((Get-B71Version $PSScriptRoot 'python') -split '\.')[0..1] -join '.'
    & py "-$pythonMinor" scripts/local.py @args
}
exit $LASTEXITCODE
