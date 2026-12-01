# Bootstrap-safe readers: the manifest also records npm bundled with Node.
function Get-B71Version([string]$Root, [string]$Tool) {
    $rows = Import-Csv (Join-Path $Root 'scripts/host-tools.manifest') -Delimiter '|'
    $versions = @($rows | Where-Object { $_.tool -eq $Tool } | Select-Object -ExpandProperty version -Unique)
    if ($versions.Count -ne 1 -or $versions[0] -notmatch '^\d+\.\d+\.\d+$') { throw "Missing or conflicting tool version: $Tool" }
    return $versions[0]
}
function Get-B71Executable([string]$Tool, [string]$Platform, [string]$Version) {
    switch ($Tool) {
        'node' { if ($Platform -like 'win-*') { return 'node.exe' }; return 'bin/node' }
        'python' { if ($Platform -like 'win-*') { return 'python/python.exe' }; return ('python/bin/python' + (($Version -split '\.')[0..1] -join '.')) }
        'uv' { if ($Platform -like 'win-*') { return 'uv.exe' }; return 'uv' }
    }
}
function Get-B71ToolPath([string]$Root, [string]$Tool, [string]$Platform) {
    $version = Get-B71Version $Root $Tool
    return (Join-Path (Join-Path $Root ".cache/host-tools/$Tool-$version-$Platform") (Get-B71Executable $Tool $Platform $version))
}
