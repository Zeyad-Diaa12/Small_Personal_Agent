<#
.SYNOPSIS
Installs the SPA Preview setup silently, checks that the installed core, llama.cpp and
cua-driver start,
then uninstalls it and checks that the user's data stays (ADR-0020).

.DESCRIPTION
Meant for a clean Windows runner (the release workflow) or a throwaway VM: it installs for the
current user into %LOCALAPPDATA%\SPA Preview and removes it again. It refuses to run where SPA
Preview is already installed, so it never replaces or removes someone's own copy. The core runs
on a scratch data folder, never on %LOCALAPPDATA%\SPA.

.PARAMETER Installer
The setup to test (default: the newest one the build script made).
#>
[CmdletBinding()]
param(
    [string]$Installer
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$repo = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$installDir = Join-Path $env:LOCALAPPDATA 'SPA Preview'

function Assert-That([bool]$Condition, [string]$Message) {
    if (-not $Condition) { throw "Smoke test failed: $Message" }
    Write-Host "  ok  $Message"
}

if (-not $Installer) {
    $found = Get-ChildItem -Path (Join-Path $repo 'companion/src-tauri/target') -Recurse `
        -Filter 'SPA Preview_*_x64-setup.exe' -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -match '\\bundle\\nsis\\' } |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $found) { throw 'No installer found. Run build.ps1 first, or pass -Installer.' }
    $Installer = $found.FullName
}
if (Test-Path -LiteralPath $installDir) {
    throw "SPA Preview is already installed in $installDir. Run this on a clean machine or VM."
}

Write-Host "Installing $(Split-Path $Installer -Leaf) ($([math]::Round((Get-Item $Installer).Length / 1MB, 1)) MB)..."
$clock = [Diagnostics.Stopwatch]::StartNew()
$p = Start-Process -FilePath $Installer -ArgumentList '/S' -PassThru -Wait
Assert-That ($p.ExitCode -eq 0) "the setup exits with 0 (took $([math]::Round($clock.Elapsed.TotalSeconds))s)"
$app = Get-ChildItem -LiteralPath $installDir -Filter '*.exe' |
    Where-Object { $_.Name -notmatch '^uninstall' } | Select-Object -First 1
Assert-That ($null -ne $app) 'the app is installed'
$core = Join-Path $installDir 'runtime/spa-core/spa-core.exe'
$server = Join-Path $installDir 'runtime/llama/llama-server.exe'
$driver = Join-Path $installDir 'runtime/cua-driver/cua-driver.exe'
# Playwright's Node.js driver, frozen with the core, runs SPA's browser (ADR-0040).
$node = Join-Path $installDir 'runtime/spa-core/_internal/playwright/driver/node.exe'
foreach ($file in $core, $server, $driver, $node,(Join-Path $installDir 'LICENSE.txt'), (Join-Path $installDir 'THIRD_PARTY_NOTICES.txt')) {
    Assert-That (Test-Path -LiteralPath $file) "$(Split-Path $file -Leaf) is installed"
}

# Windows PowerShell 5.1 turns a program's stderr into an error under 'Stop'; llama-server
# prints its version there.
function Test-Starts([string]$Exe) {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & $Exe --version *> $null; return $LASTEXITCODE -eq 0 } finally { $ErrorActionPreference = $previous }
}
Assert-That (Test-Starts $server) 'the bundled llama-server starts'
Assert-That (Test-Starts $core) 'the installed core starts'
Assert-That (Test-Starts $node) "Playwright's driver starts"
# Its telemetry and update check stay off, as for every start by SPA (ADR-0026, ADR-0039).
$env:CUA_DRIVER_RS_TELEMETRY_ENABLED = '0'
$env:CUA_DRIVER_RS_UPDATE_CHECK = '0'
try {
    $version = "$(& $driver --version 2>$null)"
    $driverOk = $LASTEXITCODE -eq 0 -and $version -match '^cua-driver '
} finally {
    Remove-Item Env:CUA_DRIVER_RS_TELEMETRY_ENABLED, Env:CUA_DRIVER_RS_UPDATE_CHECK -ErrorAction SilentlyContinue
}
Assert-That $driverOk "the bundled cua-driver starts ($version)"

# The core on a scratch data folder: it must come up and announce itself.
$data = Join-Path ([IO.Path]::GetTempPath()) ('spa-smoke-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $data | Out-Null
$env:SPA_DATA_DIR = $data
$clock.Restart()
$coreProcess = Start-Process -FilePath $core -PassThru -WindowStyle Hidden
try {
    $deadline = (Get-Date).AddSeconds(60)
    while (-not (Test-Path (Join-Path $data 'connection.json')) -and (Get-Date) -lt $deadline) {
        if ($coreProcess.HasExited) { break }
        Start-Sleep -Milliseconds 250
    }
    Assert-That (Test-Path (Join-Path $data 'connection.json')) "the core starts and listens (took $([math]::Round($clock.Elapsed.TotalSeconds, 1))s)"
    $conn = Get-Content (Join-Path $data 'connection.json') -Raw | ConvertFrom-Json
    $client = New-Object Net.Sockets.TcpClient
    $client.Connect('127.0.0.1', [int]$conn.port)
    Assert-That $client.Connected 'the core accepts connections on 127.0.0.1'
    $client.Close()
} finally {
    if (-not $coreProcess.HasExited) { & taskkill /PID $coreProcess.Id /T /F *> $null }
    Remove-Item Env:SPA_DATA_DIR
}

Write-Host 'Uninstalling...'
# A plain uninstall must keep SPA's data folder. Only a folder this test creates is used.
$spaData = Join-Path $env:LOCALAPPDATA 'SPA'
$ownData = -not (Test-Path -LiteralPath $spaData)
if ($ownData) {
    New-Item -ItemType Directory -Path $spaData | Out-Null
    $keep = Join-Path $spaData 'smoke-test-keep.txt'
    Set-Content -LiteralPath $keep -Value 'user data'
}
$uninstaller = Join-Path $installDir 'uninstall.exe'
Assert-That (Test-Path -LiteralPath $uninstaller) 'the uninstaller is installed'
$u = Start-Process -FilePath $uninstaller -ArgumentList '/S' -PassThru -Wait
Assert-That ($u.ExitCode -eq 0) 'the uninstaller exits with 0'
# NSIS runs the real uninstall from a temporary copy; give it a moment to finish.
$deadline = (Get-Date).AddSeconds(60)
while ((Test-Path -LiteralPath $app.FullName) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 500 }
Assert-That (-not (Test-Path -LiteralPath $app.FullName)) 'the app is removed'
if ($ownData) {
    Assert-That (Test-Path -LiteralPath $keep) 'a plain uninstall keeps the data folder'
    Remove-Item -LiteralPath $spaData -Recurse -Force
}
Remove-Item -LiteralPath $data -Recurse -Force
Write-Host 'Smoke test passed.'
