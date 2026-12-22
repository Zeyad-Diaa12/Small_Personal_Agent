<#
.SYNOPSIS
Builds the unsigned SPA Preview installer for Windows x64.

.PARAMETER WebView
How the installer gets Microsoft Edge WebView2, which SPA's windows need.
"Bootstrapper" (default) embeds Microsoft's small bootstrapper: Windows 11 and current
Windows 10 already have WebView2, and the rare PC without it downloads it once, as it
also must to download a model. "Offline" embeds the full WebView2 installer (about
+180 MB) for PCs that have no internet at all.

.PARAMETER PrepareOnly
Stage and check the frozen core, llama.cpp and cua-driver, then stop before building the
installer.

.PARAMETER TargetName
The Cargo output folder under companion/src-tauri/target (default "preview"). Use another
name when Windows holds a folder of an earlier build (a scan or a pending delete), which
makes bundling fail with "Access is denied".
#>
param(
    [ValidateSet('Bootstrapper', 'Offline')][string]$WebView = 'Bootstrapper',
    [switch]$PrepareOnly,
    [ValidatePattern('^[A-Za-z0-9-]{1,32}$')][string]$TargetName = 'preview'
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'  # Windows PowerShell downloads crawl with a progress bar

# Runs a native tool and fails on its exit code only. Windows PowerShell 5.1 turns a tool's
# ordinary stderr lines (PyInstaller and Cargo log there) into errors once output is
# redirected, which 'Stop' would treat as fatal. Lines are shown as they come; -Quiet keeps
# them for the caller instead.
function Invoke-Native([scriptblock]$Command, [string]$Failure, [switch]$Quiet) {
    $saved = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $lines = & $Command 2>&1 | ForEach-Object {
            $line = "$_"
            if (!$Quiet) { Write-Host $line }
            $line
        }
    } finally {
        $ErrorActionPreference = $saved
    }
    if ($LASTEXITCODE -ne 0) {
        if ($Quiet) { $lines | Write-Host }
        throw $Failure
    }
    return $lines
}

# Every build input is pinned by SHA-256 and kept in a cache, so a rebuild needs no network
# and a dropped connection is retried instead of failing the build.
function Get-PinnedFile([string]$Uri, [string]$Sha256, [string]$Name) {
    $file = Join-Path $script:cache $Name
    if ((Test-Path -LiteralPath $file) -and (Get-FileHash -LiteralPath $file).Hash -eq $Sha256) {
        return $file
    }
    for ($try = 1; $try -le 4; $try++) {
        try {
            Invoke-WebRequest -Uri $Uri -OutFile "$file.part" -UseBasicParsing -TimeoutSec 300
            if ((Get-FileHash -LiteralPath "$file.part").Hash -eq $Sha256) {
                Move-Item -LiteralPath "$file.part" -Destination $file -Force
                return $file
            }
            Write-Warning "$Name did not match its pinned checksum (try $try of 4)."
        } catch {
            Write-Warning "Could not download $Name (try $try of 4): $($_.Exception.Message)"
        }
        Start-Sleep -Seconds (5 * $try)
    }
    Remove-Item -LiteralPath "$file.part" -ErrorAction SilentlyContinue
    throw "Could not get a verified copy of $Name from $Uri."
}

function New-PreviewNsisTemplate([string]$Directory) {
    $source = Get-PinnedFile `
        'https://raw.githubusercontent.com/tauri-apps/tauri/tauri-cli-v2.13.0/crates/tauri-bundler/src/bundle/windows/nsis/installer.nsi' `
        'C9DE2FE1EB581C8A0B23EFB1D9EAE010A1B8F5B559DB19C93DE1ABD802B6A551' 'tauri-2.13.0-installer.nsi'
    $template = Join-Path $Directory 'installer.nsi'

    $text = [IO.File]::ReadAllText($source)
    $pageStart = $text.IndexOf('; 1. Confirm uninstall page', [StringComparison]::Ordinal)
    $pageEnd = $text.IndexOf('; 2. Uninstalling Page', [StringComparison]::Ordinal)
    $removeStart = $text.IndexOf('  ; Delete app data if the checkbox is selected', [StringComparison]::Ordinal)
    $removeEnd = $text.IndexOf('  !ifmacrodef NSIS_HOOK_POSTUNINSTALL', [StringComparison]::Ordinal)
    $beforeDelete = '  ; Delete the app directory and its content from disk'
    if ($pageStart -lt 0 -or $pageEnd -le $pageStart -or $removeStart -le $pageEnd -or
        $removeEnd -le $removeStart -or !$text.Contains($beforeDelete)) {
        throw 'The upstream uninstaller layout changed.'
    }
    # Swap Tauri's single "delete app data" checkbox for SPA's page (uninstaller.nsh).
    $text = $text.Remove($removeStart, $removeEnd - $removeStart)
    $text = $text.Remove($pageStart, $pageEnd - $pageStart).Insert(
        $pageStart, "!insertmacro SPA_UNINSTALL_PAGE`n`n"
    )
    $text = $text.Replace($beforeDelete, "  !insertmacro SPA_REMOVE_SELECTED_DATA`n`n$beforeDelete")
    # SPA's own welcome text (uninstaller.nsh), in place of NSIS's generic one.
    $welcome = '!insertmacro MUI_PAGE_WELCOME'
    if ($text.IndexOf($welcome, [StringComparison]::Ordinal) -lt 0) { throw 'The upstream welcome page changed.' }
    $text = $text.Replace($welcome, "!insertmacro SPA_WELCOME_TEXT`n$welcome")
    # An upgrade first clears the program files of the version before it, so files a new version
    # no longer has do not pile up. It comes after the check that closes a running SPA.
    $running = '!insertmacro CheckIfAppIsRunning "$INSTDIR\${MAINBINARYNAME}.exe" "${PRODUCTNAME}"'
    $install = $text.IndexOf('Section Install', [StringComparison]::Ordinal)
    $check = if ($install -ge 0) { $text.IndexOf($running, $install, [StringComparison]::Ordinal) } else { -1 }
    $firstFile = $text.IndexOf('; Copy main executable', [StringComparison]::Ordinal)
    if ($check -lt 0 -or $firstFile -le $check) { throw 'The upstream install section changed.' }
    $text = $text.Insert($check + $running.Length, "`n  !insertmacro SPA_CLEAR_PREVIOUS_FILES")
    [IO.File]::WriteAllText($template, $text, [Text.UTF8Encoding]::new($false))
    return $template
}

function Copy-LlamaCrt([string]$Destination, [string]$StageDirectory) {
    $crt = Join-Path $StageDirectory 'msvc'
    New-Item -ItemType Directory -Path $crt | Out-Null
    $sha256 = '9C02C9ED120F671B900E6B9471D890E3B2414117A7E53F4AE2E855466FA2B7C9'
    $source = Get-PinnedFile `
        "https://download.visualstudio.microsoft.com/download/pr/78d061c5-9ef3-42ab-98ed-3309d1095dc4/$sha256/VC_redist.x64.exe" `
        $sha256 'VC_redist.x64-14.52.37029.0.exe'

    # The SHA-pinned Microsoft 14.52.37029.0 package stores the x64 CRT in member a4 of
    # this attached cabinet. Extract it as data without running the redistributable.
    $outer = Join-Path $crt 'attached.cab'
    $bytes = [IO.File]::ReadAllBytes($source)
    $offset = 629952
    $length = [BitConverter]::ToInt32($bytes, $offset + 8)
    $stream = [IO.File]::Create($outer)
    try { $stream.Write($bytes, $offset, $length) } finally { $stream.Dispose() }
    Invoke-Native -Quiet -Failure 'Unable to extract the Microsoft x64 CRT cabinet.' {
        & expand.exe '-F:a4' $outer $crt
    } | Out-Null

    foreach ($name in 'msvcp140.dll', 'vcruntime140.dll', 'vcruntime140_1.dll', 'vcruntime140_threads.dll') {
        $member = "${name}_amd64"
        Invoke-Native -Quiet -Failure "Unable to extract $name." {
            & expand.exe "-F:$member" (Join-Path $crt 'a4') $crt
        } | Out-Null
        $file = Join-Path $crt $member
        if ((Get-AuthenticodeSignature -LiteralPath $file).Status -ne 'Valid') {
            throw "The Microsoft signature on $name could not be verified."
        }
        Copy-Item -LiteralPath $file -Destination (Join-Path $Destination $name)
    }
    Write-Host 'Staged Microsoft x64 C++ runtime 14.52.37029.0.'
}

# cua-driver for computer use (ADR-0039): only cua-driver.exe and its license and notices,
# from the official release pinned by SHA-256, signed by Cua AI, Inc. Its telemetry and
# update check stay off for the version check, as for every start by SPA (ADR-0026).
$CuaDriver = @{
    Version = '0.71.1'
    Url = 'https://github.com/trycua/cua/releases/download/cua-driver-rs-v0.71.1/cua-driver-rs-0.71.1-windows-x86_64.zip'
    Sha256 = '5AF7F30300AD273DFB828C342A5D989BBFAD42A2D4C701750899C8AA5EEAC446'
    Name = 'cua-driver-rs-0.71.1-windows-x86_64.zip'
}

function Copy-CuaDriver([string]$Destination) {
    $zip = Get-PinnedFile $CuaDriver.Url $CuaDriver.Sha256 $CuaDriver.Name
    New-Item -ItemType Directory -Path $Destination | Out-Null
    $folder = "cua-driver-rs-$($CuaDriver.Version)-windows-x86_64/"
    $wanted = @{ 'cua-driver.exe' = 'cua-driver.exe'; 'LICENSE' = 'LICENSE-cua-driver.txt'
                 'THIRD_PARTY_NOTICES.md' = 'THIRD_PARTY_NOTICES-cua-driver.md' }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [IO.Compression.ZipFile]::OpenRead($zip)
    try {
        foreach ($name in $wanted.Keys) {
            $entry = $archive.Entries | Where-Object { $_.FullName -eq ($folder + $name) }
            if ($null -eq $entry) { throw "The cua-driver archive has no $name." }
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, (Join-Path $Destination $wanted[$name]))
        }
    } finally { $archive.Dispose() }
    $exe = Join-Path $Destination 'cua-driver.exe'
    $signature = Get-AuthenticodeSignature -LiteralPath $exe
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'O="Cua AI, Inc\."') {
        throw 'The signature on cua-driver.exe is not a valid one from Cua AI, Inc.'
    }
    $private = @{ CUA_DRIVER_RS_TELEMETRY_ENABLED = '0'; CUA_DRIVER_RS_UPDATE_CHECK = '0' }
    foreach ($key in $private.Keys) { Set-Item "Env:$key" $private[$key] }
    try {
        $version = Invoke-Native -Quiet -Failure 'The staged cua-driver did not start.' { & $exe --version }
    } finally {
        foreach ($key in $private.Keys) { Remove-Item "Env:$key" -ErrorAction SilentlyContinue }
    }
    if ("$version" -notmatch [regex]::Escape("cua-driver $($CuaDriver.Version)")) {
        throw "The staged cua-driver reports '$version', not $($CuaDriver.Version)."
    }
    Write-Host "Staged cua-driver $($CuaDriver.Version)."
}

. (Join-Path $PSScriptRoot 'branding.ps1')
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$companion = Join-Path $repo 'companion'
$target = 'x86_64-pc-windows-msvc'
$work = Join-Path $companion 'src-tauri/target'
$script:cache = Join-Path $work 'installer-cache'
New-Item -ItemType Directory -Force -Path $script:cache | Out-Null
# Clear staging folders of earlier builds (best effort: a virus scan may still hold a file),
# then stage into a new folder, which is removed once the installer is built.
Get-ChildItem -LiteralPath $work -Directory -Filter 'installer-*' |
    Where-Object { $_.Name -ne 'installer-cache' } |
    ForEach-Object {
        Remove-Item -LiteralPath $_.FullName -Recurse -Force -ErrorAction SilentlyContinue
        if (Test-Path -LiteralPath $_.FullName) { Write-Warning "Could not clear $($_.Name) yet." }
    }
$stage = Join-Path $work ('installer-stage-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
New-Item -ItemType Directory -Path $stage | Out-Null
# Installer builds get their own Cargo folder, apart from `pnpm tauri build`: its copied
# resources (the frozen core) are then never mixed with another build's files.
$cargoTarget = Join-Path $work $TargetName
$env:CARGO_TARGET_DIR = $cargoTarget

Push-Location $repo
try {
    Write-Host 'Freezing the SPA core...'
    Invoke-Native -Quiet -Failure 'Unable to freeze spa-core.' {
        uv run --locked --no-sync --with 'pyinstaller==6.22.3' python -m PyInstaller `
            --clean --noconfirm --onedir --name spa-core --specpath $stage `
            --distpath $stage --workpath (Join-Path $stage 'build') `
            --collect-data jsonschema_specifications `
            --collect-all playwright `
            --add-data "$(Join-Path $repo 'packages/spa-core/src/spa_core/integrations/mcp_catalog.json');spa_core/integrations" `
            --add-data "$(Join-Path $repo 'packages/spa-core/src/spa_core/integrations/browser/reader.js');spa_core/integrations/browser" `
            packages/spa-core/src/spa_core/__main__.py
    } | Out-Null

    $core = Join-Path $stage 'spa-core/spa-core.exe'
    Invoke-Native -Failure 'The frozen core did not start.' { & $core --version } | Out-Null

    Write-Host 'Staging llama.cpp...'
    $runtime = Join-Path $stage 'llama'
    $release = @(Invoke-Native -Quiet -Failure 'Cannot resolve the runtime pin.' {
        uv run --locked --no-sync python -c 'from spa_core.runtime.setup import RUNTIME; print(RUNTIME.url); print(RUNTIME.sha256.upper()); print(RUNTIME.local)'
    })
    if ($release.Count -ne 3) { throw 'Cannot resolve the runtime pin.' }
    $archive = Get-PinnedFile $release[0] $release[1] $release[2]
    Invoke-Native -Quiet -Failure 'Unable to stage llama.cpp.' {
        uv run --locked --no-sync python -c 'from pathlib import Path; import sys; from spa_core.runtime.setup import install_runtime; install_runtime(Path(sys.argv[1]),Path(sys.argv[2]))' $archive $runtime
    } | Out-Null
    Copy-LlamaCrt $runtime $stage
    $notice = Get-PinnedFile 'https://raw.githubusercontent.com/ggml-org/llama.cpp/b12870/LICENSE' `
        '94F29BBED6A22C35B992C5C6EBF0E7C92F13B836B90F36F461C9CF2F0F1D010D' 'LICENSE-llama.cpp-b12870.txt'
    Copy-Item -LiteralPath $notice -Destination (Join-Path $runtime 'LICENSE-llama.cpp.txt')
    $server = Join-Path $runtime 'llama-server.exe'
    Invoke-Native -Quiet -Failure 'The staged llama.cpp server did not start.' { & $server --version } | Out-Null

    # The same release built for Vulkan: any recent graphics card, with nothing to download
    # after installing (ADR-0033). It gets the same C++ runtime as the processor build.
    Write-Host 'Staging llama.cpp for graphics cards (Vulkan)...'
    $vulkan = Join-Path $stage 'llama-vulkan'
    $release = @(Invoke-Native -Quiet -Failure 'Cannot resolve the Vulkan pin.' {
        uv run --locked --no-sync python -c 'from spa_core.runtime.setup import RUNTIME_VULKAN as R; print(R.url); print(R.sha256.upper()); print(R.local)'
    })
    if ($release.Count -ne 3) { throw 'Cannot resolve the Vulkan pin.' }
    $archive = Get-PinnedFile $release[0] $release[1] $release[2]
    Invoke-Native -Quiet -Failure 'Unable to stage the Vulkan build.' {
        uv run --locked --no-sync python -c 'from pathlib import Path; import sys; from spa_core.runtime.setup import install_runtime; install_runtime(Path(sys.argv[1]),Path(sys.argv[2]))' $archive $vulkan
    } | Out-Null
    foreach ($name in 'msvcp140.dll', 'vcruntime140.dll', 'vcruntime140_1.dll', 'vcruntime140_threads.dll') {
        Copy-Item -LiteralPath (Join-Path $runtime $name) -Destination (Join-Path $vulkan $name) -Force
    }
    Copy-Item -LiteralPath $notice -Destination (Join-Path $vulkan 'LICENSE-llama.cpp.txt')
    if (-not (Test-Path -LiteralPath (Join-Path $vulkan 'ggml-vulkan.dll'))) { throw 'The Vulkan build has no Vulkan backend.' }
    $gpuServer = Join-Path $vulkan 'llama-server.exe'
    Invoke-Native -Quiet -Failure 'The staged Vulkan server did not start.' { & $gpuServer --version } | Out-Null

    Write-Host 'Staging cua-driver...'
    $cua = Join-Path $stage 'cua-driver'
    Copy-CuaDriver $cua

    if ($PrepareOnly) {
        Write-Output $stage
        return
    }

    Write-Host 'Writing the third-party notices...'
    # The web view's packages come from a real build: the companion's Vite config lists the
    # package folders it bundled when SPA_NOTICES_PACKAGES names a file.
    $jsPackages = Join-Path $stage 'js-packages.json'
    $env:SPA_NOTICES_PACKAGES = $jsPackages
    try {
        Push-Location $companion
        Invoke-Native -Quiet -Failure 'Unable to build the web view.' { node node_modules/vite/bin/vite.js build } | Out-Null
    } finally {
        Pop-Location
        Remove-Item Env:SPA_NOTICES_PACKAGES -ErrorAction SilentlyContinue
    }
    $notices = Join-Path $stage 'THIRD_PARTY_NOTICES.txt'
    Invoke-Native -Quiet -Failure 'Unable to write the third-party notices.' {
        uv run --locked --no-sync python (Join-Path $PSScriptRoot 'notices.py') --js-packages $jsPackages `
            --llama-license $notice --cua-license (Join-Path $cua 'LICENSE-cua-driver.txt') `
            --cua-notices (Join-Path $cua 'THIRD_PARTY_NOTICES-cua-driver.md') `
            --cargo-manifest (Join-Path $companion 'src-tauri/Cargo.toml') --out $notices
    } | Out-Null
    Write-Host "Building the installer (WebView2: $WebView)..."
    $icons = Join-Path $companion 'src-tauri/icons'
    New-InstallerBranding -Directory $stage -Mascot (Join-Path $icons 'icon.png')
    $webviewMode = if ($WebView -eq 'Offline') { 'offlineInstaller' } else { 'embedBootstrapper' }
    $windows = @{
        webviewInstallMode = @{ type = $webviewMode }
        nsis = @{
            installMode = 'currentUser'
            template = New-PreviewNsisTemplate $stage
            installerHooks = Join-Path $PSScriptRoot 'uninstaller.nsh'
            installerIcon = Join-Path $icons 'icon.ico'
            headerImage = Join-Path $stage 'header.bmp'
            uninstallerHeaderImage = Join-Path $stage 'header.bmp'
            uninstallerIcon = Join-Path $icons 'icon.ico'
            sidebarImage = Join-Path $stage 'sidebar.bmp'
        }
    }
    $resources = @{
        ((Join-Path $stage 'spa-core') + '/') = 'runtime/spa-core/'
        ($runtime + '/') = 'runtime/llama/'
        ($vulkan + '/') = 'runtime/llama-vulkan/'
        ($cua + '/') = 'runtime/cua-driver/'
        (Join-Path $repo 'LICENSE') = 'LICENSE.txt'
        $notices = 'THIRD_PARTY_NOTICES.txt'
    }
    # The preview has its own install and Start menu name. Core data stays in LocalAppData/SPA.
    # Without a publisher, Apps & Features shows "spa", taken from the identifier.
    $bundle = @{ resources = $resources; windows = $windows; publisher = 'SPA project' }
    $overlay = @{ productName = 'SPA Preview'; bundle = $bundle }
    $overlayPath = Join-Path $stage 'installer.json'
    [IO.File]::WriteAllText($overlayPath, ($overlay | ConvertTo-Json -Depth 8), [Text.UTF8Encoding]::new($false))
    Set-Location $companion
    # Bundling fetches NSIS and the WebView2 bootstrapper, and copies files a virus scan may
    # still hold, so a failed attempt is retried once after a pause.
    for ($try = 1; ; $try++) {
        try {
            Invoke-Native -Failure 'Tauri could not build the installer.' {
                node node_modules/@tauri-apps/cli/tauri.js build --target $target --bundles nsis --ci --no-sign --config $overlayPath '--' --locked
            } | Out-Null
            break
        } catch {
            if ($try -ge 2) { throw }
            Write-Warning 'Bundling failed; retrying in 20 seconds...'
            Start-Sleep -Seconds 20
        }
    }

    $bundleDirectory = Join-Path $cargoTarget "$target/release/bundle/nsis"
    $version = (Get-Content 'src-tauri/tauri.conf.json' -Raw | ConvertFrom-Json).version
    $installerName = "SPA Preview_${version}_x64-setup.exe"
    $installer = Join-Path $bundleDirectory $installerName
    # Earlier experiment builds used other names; keep only this build's files.
    Get-ChildItem -LiteralPath $bundleDirectory -File |
        Where-Object { $_.Name -notlike "SPA Preview_${version}_x64-setup.exe*" } |
        Remove-Item -Force
    $checksum = (Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash.ToLowerInvariant()
    [IO.File]::WriteAllText("$installer.sha256", "$checksum  $installerName`n", [Text.UTF8Encoding]::new($false))
    Copy-Item -LiteralPath (Join-Path $repo 'docs/windows-quick-start.md') -Destination $bundleDirectory
    Copy-Item -LiteralPath $notices -Destination $bundleDirectory
    # Best effort: a scan may still hold PyInstaller's work files; the next build clears them.
    Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue

    $size = (Get-Item -LiteralPath $installer).Length
    Write-Host ''
    Write-Host 'SPA Preview installer ready' -ForegroundColor Green
    Write-Host ("  File     {0}" -f $installer)
    Write-Host ("  Size     {0:N1} MB" -f ($size / 1MB))
    Write-Host ("  SHA-256  {0}" -f $checksum)
    Write-Host ("  WebView2 {0}" -f $WebView)
} finally {
    Pop-Location
}
