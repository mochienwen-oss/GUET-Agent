[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^\d{1,4}\.\d{1,4}\.\d{1,4}$')][string]$Version,
    [string]$Python = '',
    [switch]$Development,
    [switch]$Unpacked
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 3
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).ProviderPath
$desktop = Join-Path $root 'desktop'
$frontend = Join-Path $root 'frontend'
$packaging = Join-Path $root 'packaging'
if (-not $Python) { $Python = 'python.exe' }
if ([System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne [System.Runtime.InteropServices.Architecture]::X64) { throw 'Use Windows x64.' }
function Invoke-Required {
    param([string]$Stage, [string]$Program, [string[]]$Parameters)
    Write-Host "[$Stage]"
    & $Program @Parameters
    if ($LASTEXITCODE -ne 0) { throw "$Stage failed with exit code $LASTEXITCODE." }
}

$sourceStamp = Join-Path $root 'SOURCE-METADATA.json'
$isGitCheckout = Test-Path -LiteralPath (Join-Path $root '.git')
if ($isGitCheckout) {
    $revision = (git -C $root rev-parse HEAD).Trim()
    if ($LASTEXITCODE -ne 0 -or $revision -notmatch '^[0-9a-f]{40}$') { throw 'Cannot identify source commit.' }
    $tree = (git -C $root rev-parse 'HEAD^{tree}').Trim()
    if ($LASTEXITCODE -ne 0 -or $tree -notmatch '^[0-9a-f]{40}$') { throw 'Cannot identify source tree.' }
    if (-not $Development) {
        $dirty = @(git -C $root status --porcelain=v1 --untracked-files=normal)
        if ($LASTEXITCODE -ne 0 -or $dirty.Count) { throw 'Release builds require a clean tracked checkout; use -Development for preview.' }
    }
} elseif (Test-Path -LiteralPath $sourceStamp) {
    $src = Get-Content -LiteralPath $sourceStamp -Raw | ConvertFrom-Json
    $revision = $src.commit
    $tree = $src.tree
    if ($revision -notmatch '^[0-9a-f]{40}$' -or $tree -notmatch '^[0-9a-f]{40}$' -or $Version -ne $src.version) {
        throw 'The source archive version or commit stamp is invalid.'
    }
} else { throw 'Build from a Git checkout or the corresponding source archive.' }
foreach ($dir in @($root, $frontend, (Join-Path $root 'backend'), $desktop)) {
    $envFiles = @(Get-ChildItem -LiteralPath $dir -Force -File -Filter '.env*' | Where-Object { $_.Name -notmatch '\.example$' })
    if ($envFiles.Count) { throw 'Use a clean checkout without private .env files.' }
}

$stamp = [Guid]::NewGuid().ToString('N')
$stage = Join-Path $packaging ".stage/$stamp"
$output = if ($Development) { Join-Path $root "release/preview/$stamp" } else { Join-Path $root "release/$Version/$stamp" }
$stage, $output | ForEach-Object { [void](New-Item -Path $_ -ItemType Directory -Force) }
$envNames = @('GUET_PACKAGE_STAGE','GUET_PACKAGE_OUTPUT','CSC_LINK','CSC_KEY_PASSWORD','WIN_CSC_LINK','WIN_CSC_KEY_PASSWORD','CSC_IDENTITY_AUTO_DISCOVERY','ELECTRON_OVERRIDE_DIST_PATH','ELECTRON_SKIP_BINARY_DOWNLOAD','GUET_CAMPUS_SERVICE_ORIGIN')
$prior = @{}
foreach ($name in $envNames) { $prior[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
try {
    $env:GUET_PACKAGE_STAGE = "../packaging/.stage/$stamp"
    $env:GUET_PACKAGE_OUTPUT = $output.Replace('\','/')
    foreach ($name in @('CSC_LINK','CSC_KEY_PASSWORD','WIN_CSC_LINK','WIN_CSC_KEY_PASSWORD','ELECTRON_OVERRIDE_DIST_PATH','ELECTRON_SKIP_BINARY_DOWNLOAD','GUET_CAMPUS_SERVICE_ORIGIN')) {
        [Environment]::SetEnvironmentVariable($name, $null, 'Process')
    }
    $env:CSC_IDENTITY_AUTO_DISCOVERY = 'false'
    $electron = Join-Path $desktop 'node_modules/electron/dist'
    Push-Location -LiteralPath $desktop
    try {
        if (-not (Test-Path -LiteralPath (Join-Path $electron 'electron.exe') -PathType Leaf)) {
            Invoke-Required 'Prepare locked Electron runtime' 'node.exe' @('-e',"require('electron')")
        }
    } finally { Pop-Location }
    $pkg = Get-Content -LiteralPath (Join-Path $desktop 'package.json') -Raw | ConvertFrom-Json
    if ($Version -ne $pkg.version) { throw 'Version must match the desktop source manifest.' }
    $runtime = (Get-Content -LiteralPath (Join-Path $electron 'version') -Raw).Trim()
    if ($runtime -ne $pkg.devDependencies.electron) { throw 'Locked Electron version mismatch; rerun npm ci.' }
    Invoke-Required 'Build campus desktop renderer' 'npm.cmd' @('--prefix', $frontend, 'run', 'build:desktop')
    Invoke-Required 'Check Electron sources' 'npm.cmd' @('--prefix', $desktop, 'run', 'build')
    $renderer = Join-Path $frontend 'dist-desktop'
    if (-not (Test-Path -LiteralPath (Join-Path $renderer 'desktop.html') -PathType Leaf)) { throw 'Desktop entry not built.' }
    Copy-Item -LiteralPath $renderer -Destination (Join-Path $stage 'renderer') -Recurse
    $licenses = Join-Path $stage 'licenses'
    [void](New-Item -Path $licenses -ItemType Directory)
    Copy-Item -LiteralPath (Join-Path $root 'THIRD_PARTY_NOTICES.md') -Destination (Join-Path $licenses 'THIRD_PARTY_NOTICES.md')
    Invoke-Required 'Collect frontend dependency licenses' $Python @((Join-Path $packaging 'windows/release_files.py'),'licenses',$root,$licenses)
    $buildInfo = [ordered]@{ version=$Version; commit=$revision; tree=$tree; architecture='x64'; development=[bool]$Development; signed=$false; variant='campus-dashscope-091-preview'; local_host=$false; loopback_only=$true; fixture_server_bundled=$false; deployment_config_bundled=$false; rag=$false; delivery=$(if($Unpacked){'portable'}else{'setup'}) }
    [IO.File]::WriteAllText((Join-Path $stage 'BUILD-INFO.json'),($buildInfo | ConvertTo-Json),[Text.UTF8Encoding]::new($false))
    Push-Location -LiteralPath $desktop
    try {
        $builder = Join-Path $desktop 'node_modules/.bin/electron-builder.cmd'
        $flags = @('--win','--x64','--config','electron-builder.yml','--publish','never',"-c.extraMetadata.version=$Version",'-c.electronDist=node_modules/electron/dist')
        if ($Unpacked) { $flags += '--dir' }
        Invoke-Required 'Bundle Windows campus preview' $builder $flags
    } finally { Pop-Location }
    $appRoot = Join-Path $output 'win-unpacked'
    $resources = Join-Path $appRoot 'resources'
    foreach ($entry in @('GUET-Campus-DashScope-091.exe','resources/renderer/desktop.html','resources/guet-agent.ico','resources/licenses/THIRD_PARTY_NOTICES.md','resources/BUILD-INFO.json','resources/app.asar')) {
        if (-not (Test-Path -LiteralPath (Join-Path $appRoot $entry) -PathType Leaf)) { throw "Incomplete app: $entry." }
    }
    foreach ($forbidden in @('agent-host','bin','licenses/python')) {
        if (Test-Path -LiteralPath (Join-Path $resources $forbidden)) { throw "Unexpected local runtime: $forbidden." }
    }
    $sourceIcon = Join-Path $desktop 'resources/guet-agent.ico'
    if ((Get-FileHash -LiteralPath (Join-Path $resources 'guet-agent.ico')).Hash -ne (Get-FileHash -LiteralPath $sourceIcon).Hash) { throw 'Application icon does not match.' }
    foreach ($asset in @('brand/ai-badge-white.png','brand/app-icon-192.png','brand/app-icon-512.png','brand/apple-touch-icon.png','brand/favicon.png','fonts/outfit-latin-wght.woff2')) {
        $copied = Join-Path $resources "renderer/$asset"
        if (-not (Test-Path -LiteralPath $copied -PathType Leaf) -or (Get-FileHash -LiteralPath $copied).Hash -ne (Get-FileHash -LiteralPath (Join-Path $frontend "public/$asset")).Hash) { throw "Shared desktop asset does not match: $asset." }
    }
    $outInfo = Get-Content -LiteralPath (Join-Path $resources 'BUILD-INFO.json') -Raw | ConvertFrom-Json
    if ($outInfo.commit -ne $revision -or $outInfo.tree -ne $tree) { throw 'Bundled build stamp does not match source.' }
    if (-not $Unpacked -and -not (Test-Path -LiteralPath (Join-Path $output "GUET-Campus-DashScope-091-Setup-$Version-x64.exe") -PathType Leaf)) { throw 'NSIS setup file was not built.' }
    if (-not $Development -and $isGitCheckout) {
        Invoke-Required 'Export clean source archive' $Python @((Join-Path $packaging 'windows/release_files.py'),'source',$root,$output,$Version,$revision,$tree)
    }
    [IO.File]::WriteAllText((Join-Path $output 'BUILD-INFO.json'),($buildInfo | ConvertTo-Json),[Text.UTF8Encoding]::new($false))
    Write-Output "GUET_DESKTOP_OUTPUT=$output"
} finally {
    foreach ($name in $envNames) { [Environment]::SetEnvironmentVariable($name, $prior[$name], 'Process') }
}
