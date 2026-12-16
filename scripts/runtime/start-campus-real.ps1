[CmdletBinding()]
param(
    [string]$Python = 'python.exe',
    [string]$DesktopExe,
    [switch]$VerifyOnly
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 3
if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) { throw 'Use the Windows test client for this launcher.' }
$source = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$serverScript = Join-Path $source 'scripts\runtime\campus_real_local.py'
if (!(Test-Path -LiteralPath $serverScript -PathType Leaf)) {
    throw 'Use the matching 0.8.11 source tree or extract its source ZIP next to your work.'
}
$pythonExe = if (Test-Path -LiteralPath $Python -PathType Leaf) {
    (Resolve-Path -LiteralPath $Python).Path
} else {
    (Get-Command -Name $Python -CommandType Application -ErrorAction Stop).Source
}
$clientExe = $null
if (!$VerifyOnly) {
    if (!$DesktopExe) { throw 'Pass -DesktopExe with the released GUET-Campus-Breath-0811.exe path.' }
    $clientExe = (Resolve-Path -LiteralPath $DesktopExe).Path
    if ((Split-Path -Leaf $clientExe) -ne 'GUET-Campus-Breath-0811.exe') {
        throw 'Use the isolated GUET-Campus-Breath-0811.exe, not the older GUET-Campus.exe.'
    }
    $stamp = Get-Content -LiteralPath (Join-Path (Split-Path -Parent $clientExe) 'resources\BUILD-INFO.json') -Raw -Encoding utf8 | ConvertFrom-Json
    if ($stamp.version -ne '0.8.11' -or $stamp.variant -ne 'campus-breath-0811-preview' -or !$stamp.loopback_only -or $stamp.rag -or $stamp.delivery -ne 'portable') {
        throw 'The app is not the matching 0.8.11 loopback-only test client.'
    }
}
function wrap([string]$arg) {
    if ($arg -match '["\r\n]') { throw 'Unexpected argument characters.' }
    return '"' + $arg + '"'
}
$tempBase = (Resolve-Path -LiteralPath ([IO.Path]::GetTempPath())).Path.TrimEnd('\')
$reports = Join-Path $tempBase ('guet-campus-real-run-' + [guid]::NewGuid().ToString('N'))
[void](New-Item -Path $reports -ItemType Directory)
$stdOut = Join-Path $reports 'server.stdout'
$stdErr = Join-Path $reports 'server.stderr'
$backend = $null
$certFolder = $null
try {
    $startArgs = "-I -B $(wrap $serverScript) --parent-pid $PID --minutes 60"
    $backend = Start-Process -FilePath $pythonExe -ArgumentList $startArgs -WorkingDirectory $source -WindowStyle Hidden -PassThru -RedirectStandardOutput $stdOut -RedirectStandardError $stdErr
    $deadline = [DateTime]::UtcNow.AddSeconds(22)
    $ready = $null
    while ([DateTime]::UtcNow -lt $deadline) {
        $line = if (Test-Path -LiteralPath $stdOut -PathType Leaf) { Get-Content -LiteralPath $stdOut -Encoding utf8 -TotalCount 1 }
        if ($line) {
            $ready = $line | ConvertFrom-Json
            break
        }
        if ($backend.HasExited) { throw 'Local server failed to launch. Check test Python dependencies; no live service was started.' }
        Start-Sleep -Milliseconds 150
    }
    if (!$ready -or $ready.kind -ne 'ready' -or $ready.mode -ne 'real-school' -or $ready.origin -notmatch '^https://127\.0\.0\.1:[1-9][0-9]{3,4}$') {
        throw 'No verified loopback service announced readiness.'
    }
    $ca = (Resolve-Path -LiteralPath $ready.ca_cert).Path
    $tlsRoot = Split-Path -Parent $ca
    if (!(Split-Path -Leaf $ca).Equals('ca.pem') -or !(Split-Path -Parent $tlsRoot).Equals($tempBase,[StringComparison]::OrdinalIgnoreCase) -or (Split-Path -Leaf $tlsRoot) -notmatch '^guet-campus-real-(?!synthetic-)[A-Za-z0-9_-]+$') {
        throw 'The local CA did not originate in the isolated real-school runner directory.'
    }
    $certFolder = $tlsRoot
    $probe = @'
import json, ssl, sys
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler, HTTPSHandler
url, ca = sys.argv[1:3]
context = ssl.create_default_context(cafile=ca)
opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context))
with opener.open(url + '/api/health', timeout=4) as response:
    assert response.status == 200
    assert json.load(response) == {'status': 'ok', 'service': 'guet-campus-mfa-086-preview',
                                   'mode': 'real-school', 'rag': False, 'school_auth': True, 'schedule': True}
for route in ('/api/campus/course-table', '/api/portal/overview', '/api/profile/email-notifications', '/api/campus/profile'):
    request = Request(url + route)
    try:
        opener.open(request, timeout=4)
        raise RuntimeError('A private campus function did not reject an anonymous caller')
    except HTTPError as error:
        if error.code != 401:
            raise
try:
    payload = json.dumps(dict(text='guest check')).encode('utf-8')
    opener.open(Request(url + '/api/campus/chat', method='POST', data=payload,
                        headers={'Content-Type':'application/json'}), timeout=4)
    raise RuntimeError('Guest can reach the campus chat')
except HTTPError as error:
    if error.code != 401:
        raise
print(f'REAL_CAMPUS_BREATH_0811_READY {url} TLS=verified anonymous_private_and_chat=401 RAG=off model=off mailing=off')
'@
    & $pythonExe -I -B -c $probe $ready.origin $ca
    if ($LASTEXITCODE) { throw 'The authenticated local service check did not pass.' }
    if (!$VerifyOnly) {
        Write-Host 'REAL GUET desktop services. RAG and actual email delivery are disabled. Enter credentials yourself in GUET-Campus-Breath-0811, never in this console.'
        $names = @('GUET_CAMPUS_SERVICE_ORIGIN','GUET_CAMPUS_EXPECT_MODE','NODE_EXTRA_CA_CERTS','ELECTRON_RUN_AS_NODE','NODE_OPTIONS','NODE_TLS_REJECT_UNAUTHORIZED','NODE_USE_ENV_PROXY','NO_PROXY','HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')
        $previous = @{}
        foreach ($name in $names) { $previous[$name] = [Environment]::GetEnvironmentVariable($name,'Process') }
        try {
            foreach ($name in $names) { [Environment]::SetEnvironmentVariable($name,$null,'Process') }
            $env:GUET_CAMPUS_SERVICE_ORIGIN = $ready.origin
            $env:GUET_CAMPUS_EXPECT_MODE = 'real-school'
            $env:NODE_EXTRA_CA_CERTS = $ca
            $env:NO_PROXY = '127.0.0.1'
            $client = Start-Process -FilePath $clientExe -WorkingDirectory (Split-Path -Parent $clientExe) -WindowStyle Normal -PassThru
        } finally {
            foreach ($name in $names) { [Environment]::SetEnvironmentVariable($name,$previous[$name],'Process') }
        }
        $client.WaitForExit()
        if ($client.ExitCode -ne 0) { throw "Local client quit with exit code $($client.ExitCode)" }
    }
} finally {
    if ($backend -and !$backend.HasExited) {
        Stop-Process -Id $backend.Id -ErrorAction SilentlyContinue
        $backend.WaitForExit(2000) | Out-Null
    }
    # Never recursively delete. These are only the known files in the checked runner dirs.
    if ($certFolder -and (Test-Path -LiteralPath $certFolder -PathType Container)) {
        foreach ($name in 'ca.pem','server.pem','server-key.pem') {
            $file = Join-Path $certFolder $name
            if (Test-Path -LiteralPath $file -PathType Leaf) { Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue }
        }
        if (!(Get-ChildItem -LiteralPath $certFolder -Force -ErrorAction SilentlyContinue)) {
            Remove-Item -LiteralPath $certFolder -ErrorAction SilentlyContinue
        }
    }
}
