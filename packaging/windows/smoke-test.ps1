<#
.SYNOPSIS
Installs the SPA Preview setup silently, checks what it installs and that the core, llama.cpp,
cua-driver and Playwright's driver start, installs it again over itself (an upgrade) and checks that
files of an older version are gone, then uninstalls it and checks that nothing is left but the user's data (ADR-0020).

.DESCRIPTION
Meant for a clean Windows runner (the release workflow) or a throwaway VM: it installs for the
current user into %LOCALAPPDATA%\SPA Preview and removes it again. It refuses to run where SPA
Preview is already installed, so it never replaces or removes someone's own copy. The core runs
on a scratch data folder, never on %LOCALAPPDATA%\SPA.

Last, it installs once more and uninstalls with /DELETEAPPDATA, with LOCALAPPDATA and APPDATA
pointed at a scratch folder for the uninstaller only: the core that removes the data reads
them, so only the fake data made there is removed.

.PARAMETER Installer
The setup to test (default: the newest one the build script made).

.PARAMETER Previous
An earlier setup to install first, so the setup under test runs as an upgrade over it.
#>
[CmdletBinding()]
param(
    [string]$Installer,
    [string]$Previous
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$repo = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$installDir = Join-Path $env:LOCALAPPDATA 'SPA Preview'
$version = (Get-Content (Join-Path $repo 'companion/src-tauri/tauri.conf.json') -Raw | ConvertFrom-Json).version
$shortcut = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\SPA Preview.lnk'
$uninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\SPA Preview'

function Assert-That([bool]$Condition, [string]$Message) {
    if (-not $Condition) { throw "Smoke test failed: $Message" }
    Write-Host "  ok  $Message"
}

function Install-Setup([string]$Setup, [string]$What) {
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $p = Start-Process -FilePath $Setup -ArgumentList '/S' -PassThru -Wait
    Assert-That ($p.ExitCode -eq 0) "$What exits with 0 (took $([math]::Round($clock.Elapsed.TotalSeconds))s)"
}

function Uninstall-Spa([string[]]$Arguments, [string]$What) {
    $app = Join-Path $installDir 'spa-companion.exe'
    $u = Start-Process -FilePath (Join-Path $installDir 'uninstall.exe') -ArgumentList $Arguments -PassThru -Wait
    Assert-That ($u.ExitCode -eq 0) "$What exits with 0"
    # NSIS runs the real uninstall from a temporary copy; give it a moment to finish.
    $deadline = (Get-Date).AddSeconds(60)
    while ((Test-Path -LiteralPath $installDir) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 500 }
    Assert-That (-not (Test-Path -LiteralPath $app)) 'the app is removed'
}

# Every program file under the install folder, as paths relative to it.
function Get-InstalledFiles {
    @(Get-ChildItem -LiteralPath $installDir -Recurse -File -Force |
        ForEach-Object { $_.FullName.Substring($installDir.Length + 1) } | Sort-Object)
}

# SPA's processes still running from the install folder (none should be after an uninstall).
function Get-InstalledProcesses {
    @(Get-CimInstance Win32_Process | Where-Object {
        $_.ExecutablePath -and $_.ExecutablePath.StartsWith($installDir, [StringComparison]::OrdinalIgnoreCase)
    })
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

if ($Previous) {
    Write-Host "Installing the earlier $(Split-Path $Previous -Leaf)..."
    Install-Setup $Previous 'the earlier setup'
}
Write-Host "Installing $(Split-Path $Installer -Leaf) ($([math]::Round((Get-Item $Installer).Length / 1MB, 1)) MB)..."
Install-Setup $Installer $(if ($Previous) { 'the setup, as an upgrade,' } else { 'the setup' })
$installed = Get-InstalledFiles
$app = Get-ChildItem -LiteralPath $installDir -Filter '*.exe' |
    Where-Object { $_.Name -notmatch '^uninstall' } | Select-Object -First 1
Assert-That ($null -ne $app) 'the app is installed'
$core = Join-Path $installDir 'runtime/spa-core/spa-core.exe'
$catalog = Join-Path (Split-Path $core) '_internal/spa_core/integrations/mcp_catalog.json'
Assert-That (Test-Path -LiteralPath $catalog -PathType Leaf) 'The offline MCP catalog is installed'
$server = Join-Path $installDir 'runtime/llama/llama-server.exe'
$gpuServer = Join-Path $installDir 'runtime/llama-vulkan/llama-server.exe'
$gpuBackend = Join-Path $installDir 'runtime/llama-vulkan/ggml-vulkan.dll'
$driver = Join-Path $installDir 'runtime/cua-driver/cua-driver.exe'
# Playwright's Node.js driver, frozen with the core, runs SPA's browser (ADR-0040).
$node = Join-Path $installDir 'runtime/spa-core/_internal/playwright/driver/node.exe'
foreach ($file in $core, $server, $gpuServer, $gpuBackend, $driver, $node,(Join-Path $installDir 'LICENSE.txt'), (Join-Path $installDir 'THIRD_PARTY_NOTICES.txt')) {
    Assert-That (Test-Path -LiteralPath $file) "$(Split-Path $file -Leaf) is installed"
}
Assert-That (Test-Path -LiteralPath $shortcut) 'the Start menu shortcut is there'
$entry = Get-ItemProperty -LiteralPath $uninstallKey
Assert-That ($entry.DisplayName -eq 'SPA Preview' -and $entry.Publisher -eq 'SPA project') "Apps & Features lists '$($entry.DisplayName)' by '$($entry.Publisher)'"
Assert-That ($entry.DisplayVersion -eq $version) "Apps & Features shows version $($entry.DisplayVersion)"

# Windows PowerShell 5.1 turns a program's stderr into an error under 'Stop'; llama-server
# prints its version there.
function Test-Starts([string]$Exe) {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & $Exe --version *> $null; return $LASTEXITCODE -eq 0 } finally { $ErrorActionPreference = $previous }
}
Assert-That (Test-Starts $server) 'the bundled llama-server starts'
Assert-That (Test-Starts $gpuServer) 'the bundled Vulkan llama-server starts'
Assert-That (Test-Starts $core) 'the installed core starts'
Assert-That (Test-Starts $node) "Playwright's driver starts"
# Its telemetry and update check stay off, as for every start by SPA (ADR-0026, ADR-0039).
$env:CUA_DRIVER_RS_TELEMETRY_ENABLED = '0'
$env:CUA_DRIVER_RS_UPDATE_CHECK = '0'
try {
    $driverVersion = "$(& $driver --version 2>$null)"
    $driverOk = $LASTEXITCODE -eq 0 -and $driverVersion -match '^cua-driver '
} finally {
    Remove-Item Env:CUA_DRIVER_RS_TELEMETRY_ENABLED, Env:CUA_DRIVER_RS_UPDATE_CHECK -ErrorAction SilentlyContinue
}
Assert-That $driverOk "the bundled cua-driver starts ($driverVersion)"

# The core on a scratch data folder: it must come up and announce itself.
$data = Join-Path ([IO.Path]::GetTempPath()) ('spa-smoke-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $data | Out-Null
$env:SPA_DATA_DIR = $data
$clock = [Diagnostics.Stopwatch]::StartNew()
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

Write-Host 'Installing again over it...'
# An upgrade clears what an older version left: one planted file in each of SPA's program folders.
$old = foreach ($folder in 'spa-core/_internal', 'llama', 'llama-vulkan', 'cua-driver') {
    $path = Join-Path $installDir "runtime/$folder/left-by-an-older-version.dll"
    Set-Content -LiteralPath $path -Value 'old'
    $path
}
Install-Setup $Installer 'the setup, over an installed SPA,'
Assert-That (@($old | Where-Object { Test-Path -LiteralPath $_ }).Count -eq 0) 'files of an older version are gone'
Assert-That (Test-Starts $core) 'the core still starts'

Write-Host 'Uninstalling...'
# A plain uninstall must keep SPA's data folder. Only a folder this test creates is used.
$spaData = Join-Path $env:LOCALAPPDATA 'SPA'
$ownData = -not (Test-Path -LiteralPath $spaData)
if ($ownData) {
    New-Item -ItemType Directory -Path $spaData | Out-Null
    $keep = Join-Path $spaData 'smoke-test-keep.txt'
    Set-Content -LiteralPath $keep -Value 'user data'
}
Uninstall-Spa @('/S') 'the uninstaller'
Assert-That (-not (Test-Path -LiteralPath $installDir)) 'the install folder is gone'
Assert-That (-not (Test-Path -LiteralPath $shortcut)) 'the Start menu shortcut is gone'
Assert-That (-not (Test-Path -LiteralPath $uninstallKey)) 'Apps & Features no longer lists SPA'
Assert-That (@(Get-InstalledProcesses).Count -eq 0) 'no SPA process is left running'
if ($ownData) {
    Assert-That (Test-Path -LiteralPath $keep) 'a plain uninstall keeps the data folder'
    Remove-Item -LiteralPath $spaData -Recurse -Force
}

Write-Host 'Installing once more, then uninstalling with "remove my data"...'
Install-Setup $Installer 'the setup'
$extra = @(Compare-Object $installed (Get-InstalledFiles) | ForEach-Object { $_.InputObject })
Assert-That ($extra.Count -eq 0) "$(if ($Previous) { 'the upgrade' } else { 'the first install' }) left exactly the files of a clean install $($extra | Select-Object -First 5)"
$fake = Join-Path ([IO.Path]::GetTempPath()) ('spa-smoke-data-' + [guid]::NewGuid().ToString('N'))
$fakeData = Join-Path $fake 'Local\SPA'
New-Item -ItemType Directory -Path $fakeData -Force | Out-Null
# What the installed core really wrote on its scratch folder, then files that only use makes.
Copy-Item -Path (Join-Path $data '*') -Destination $fakeData -Recurse -Force
Assert-That (Test-Path -LiteralPath (Join-Path $fakeData 'watches.db')) "the test data holds the core's own files"
foreach ($file in 'models\starter.gguf', 'browser\Default\Cookies', 'performance.json', 'reflexes.json', 'shortcuts.json') {
    $path = Join-Path $fakeData $file
    New-Item -ItemType Directory -Path (Split-Path $path) -Force | Out-Null
    Set-Content -LiteralPath $path -Value 'test'
}
New-Item -ItemType Directory -Path (Join-Path $fake 'Roaming\dev.spa.companion') -Force | Out-Null
$realLocal, $realRoaming = $env:LOCALAPPDATA, $env:APPDATA
$env:LOCALAPPDATA = Join-Path $fake 'Local'
$env:APPDATA = Join-Path $fake 'Roaming'
try {
    Uninstall-Spa @('/S', '/DELETEAPPDATA') 'the uninstaller with /DELETEAPPDATA'
} finally {
    $env:LOCALAPPDATA, $env:APPDATA = $realLocal, $realRoaming
}
Assert-That (-not (Test-Path -LiteralPath $fakeData)) 'the chosen data is removed, with every file the core wrote and website sign-ins'
Assert-That (-not (Test-Path -LiteralPath (Join-Path $fake 'Roaming\dev.spa.companion'))) "the companion's own data is removed"
Remove-Item -LiteralPath $fake -Recurse -Force
Remove-Item -LiteralPath $data -Recurse -Force
Write-Host 'Smoke test passed.'
