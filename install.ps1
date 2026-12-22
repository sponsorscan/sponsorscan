# Installs sponsorscan for this user, with nothing to set up first:
#
#     powershell -ExecutionPolicy ByPass -c "irm https://sponsorscan.org/install.ps1 | iex"
#
# Everything goes into one folder: uv (Astral's Python installer) at a pinned
# version, the latest verified release (or main until the first tagged release
# with SHA256SUMS is published), Python 3.12 and the dependencies.
# It adds a `sponsorscan` command to PATH and opens the dashboard. On a copy that
# is already installed, it updates it instead. docs/REFERENCE.md#installed-copy
# describes the result.
#
# Environment variables:
#
# SPONSORSCAN_HOME      Where to install. Default: %USERPROFILE%\.sponsorscan
# SPONSORSCAN_SOURCE    A local checkout to install instead of downloading (CI)
# SPONSORSCAN_NO_START  Set to 1 to finish without opening the dashboard
#
# Errors are thrown, not exited: pasted straight into a PowerShell window, `exit`
# would close the window, while a throw prints the message and returns.

$PrevErrorAction = $ErrorActionPreference
$PrevProgress = $ProgressPreference
$PrevUvPy = $env:UV_PYTHON_INSTALL_DIR
$PrevUvCache = $env:UV_CACHE_DIR
$PrevUvPref = $env:UV_PYTHON_PREFERENCE

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'  # the progress bar makes downloads crawl in PowerShell 5.1
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$UvVersion = '0.13.8'
$Repo = 'sponsorscan/sponsorscan'
$RawInstallDir = if ($env:SPONSORSCAN_HOME) { $env:SPONSORSCAN_HOME } else { Join-Path $env:USERPROFILE '.sponsorscan' }
$InstallDir = [IO.Path]::GetFullPath((Join-Path (Get-Location).ProviderPath $RawInstallDir))
if ([IO.Path]::IsPathRooted($RawInstallDir)) {
    $InstallDir = [IO.Path]::GetFullPath($RawInstallDir)
}
$Bin = Join-Path $InstallDir 'bin'
$Launcher = Join-Path $Bin 'sponsorscan.cmd'
$Uv = Join-Path $Bin 'uv.exe'
$Venv = Join-Path $InstallDir '.venv'
$VenvPython = Join-Path $Venv 'Scripts\python.exe'
$SystemTar = Join-Path $env:SystemRoot 'System32\tar.exe'
if (-not (Test-Path $SystemTar)) { $SystemTar = 'tar' }

$env:UV_PYTHON_INSTALL_DIR = Join-Path $InstallDir 'python'
$env:UV_CACHE_DIR = Join-Path $InstallDir 'cache'
$env:UV_PYTHON_PREFERENCE = 'only-managed'

# Only delegate to `update` when the existing installation is intact; otherwise repair it.
if ((Test-Path (Join-Path $InstallDir 'app\.sponsorscan-commit')) `
        -and (Test-Path $Launcher) `
        -and (Test-Path $Uv) `
        -and (Test-Path $VenvPython) `
        -and -not $env:SPONSORSCAN_SOURCE) {
    Write-Host "sponsorscan is already installed in $InstallDir, so this updates it."
    try {
        & $Launcher update
    } finally {
        $ErrorActionPreference = $PrevErrorAction
        $ProgressPreference = $PrevProgress
        $env:UV_PYTHON_INSTALL_DIR = $PrevUvPy
        $env:UV_CACHE_DIR = $PrevUvCache
        $env:UV_PYTHON_PREFERENCE = $PrevUvPref
    }
    return
}

New-Item -ItemType Directory -Force -Path $Bin | Out-Null
# Inside the install folder, so the final move never crosses drives.
$Tmp = Join-Path $InstallDir ('.install-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $Tmp | Out-Null

try {
    Write-Host "Installing sponsorscan into $InstallDir"

    Write-Host "  1/4  uv $UvVersion"
    $UvInstaller = Join-Path $Tmp 'uv-install.ps1'
    Invoke-WebRequest -UseBasicParsing "https://astral.sh/uv/$UvVersion/install.ps1" -OutFile $UvInstaller
    $env:UV_UNMANAGED_INSTALL = $Bin
    try {
        & powershell -NoProfile -ExecutionPolicy ByPass -Command "[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12; & '$UvInstaller'" | Out-Null
        if ($LASTEXITCODE) { throw "uv installer exited with code $LASTEXITCODE." }
    } finally {
        Remove-Item Env:UV_UNMANAGED_INSTALL -ErrorAction SilentlyContinue
    }
    if (-not (Test-Path $Uv)) {
        throw "uv could not be downloaded from astral.sh. If your network blocks it, install from source: https://github.com/$Repo#install-from-source"
    }

    Write-Host "  2/4  sponsorscan's code"
    $App = Join-Path $Tmp 'app'
    if ($env:SPONSORSCAN_SOURCE) {
        New-Item -ItemType Directory -Path $App | Out-Null
        Get-ChildItem -Force $env:SPONSORSCAN_SOURCE |
            Where-Object { $_.Name -notin @('.git', '.venv') -and $_.Extension -ne '.db' } |
            Copy-Item -Destination $App -Recurse -Force
        $Version = 'local'
    } else {
        $Tarball = Join-Path $Tmp 'code.tar.gz'
        $Version = $null
        try {
            $Releases = Invoke-RestMethod -UseBasicParsing -Headers @{
                'Accept' = 'application/vnd.github+json'
                'User-Agent' = 'sponsorscan-installer'
            } "https://api.github.com/repos/$Repo/releases?per_page=20"
            foreach ($Rel in @($Releases)) {
                if ($Rel.draft -or $Rel.prerelease) { continue }
                if ($Rel.tag_name -notmatch '^v\d+\.\d+\.\d+') { continue }
                $TarName = "sponsorscan-$($Rel.tag_name).tar.gz"
                $TarAsset = $Rel.assets | Where-Object { $_.name -eq $TarName } | Select-Object -First 1
                $SumAsset = $Rel.assets | Where-Object { $_.name -eq 'SHA256SUMS' } | Select-Object -First 1
                if ($TarAsset -and $SumAsset) {
                    $SumsPath = Join-Path $Tmp 'SHA256SUMS'
                    Invoke-WebRequest -UseBasicParsing $SumAsset.browser_download_url -OutFile $SumsPath
                    Invoke-WebRequest -UseBasicParsing $TarAsset.browser_download_url -OutFile $Tarball
                    $Expected = $null
                    foreach ($Line in (Get-Content $SumsPath)) {
                        $Parts = ($Line.Trim() -split '\s+')
                        if ($Parts.Length -ge 2 -and ($Parts[-1].TrimStart('*') -eq $TarName)) {
                            $Expected = $Parts[0].ToLowerInvariant()
                            break
                        }
                    }
                    if (-not $Expected) { throw "SHA256SUMS did not list $TarName." }
                    $Actual = (Get-FileHash -Algorithm SHA256 $Tarball).Hash.ToLowerInvariant()
                    if ($Actual -ne $Expected) { throw "SHA-256 verification failed for $($Rel.tag_name)." }
                    $Version = $Rel.tag_name
                    break
                }
            }
        } catch {
            if ($_.Exception.Message -like 'SHA-256*' -or $_.Exception.Message -like 'SHA256SUMS*') { throw }
        }
        if (-not $Version) {
            try {
                $Sha = (Invoke-RestMethod -UseBasicParsing -Headers @{ 'User-Agent' = 'sponsorscan-installer' } "https://api.github.com/repos/$Repo/commits/main").sha
                if ($Sha -notmatch '^[0-9a-f]{40}$') { throw "GitHub returned an unexpected commit hash." }
                Invoke-WebRequest -UseBasicParsing "https://codeload.github.com/$Repo/tar.gz/$Sha" -OutFile $Tarball
                $Version = $Sha
            } catch {
                throw "the code could not be downloaded from GitHub ($($_.Exception.Message)). Check your connection and run this again."
            }
        }
        $Unpacked = Join-Path $Tmp 'unpacked'
        New-Item -ItemType Directory -Path $Unpacked | Out-Null
        & $SystemTar -xzf $Tarball -C $Unpacked
        if ($LASTEXITCODE) { throw "the code could not be unpacked. This needs Windows 10 (1803) or newer, which ships tar." }
        $Top = Get-ChildItem -Directory $Unpacked | Select-Object -First 1
        if (-not $Top) { throw "the downloaded archive did not contain an app folder." }
        Move-Item $Top.FullName $App
    }
    [IO.File]::WriteAllText((Join-Path $App '.sponsorscan-commit'), "$Version`n")

    Write-Host "  3/4  Python 3.12 and the dependencies"
    & $Uv python install 3.12 -q
    if ($LASTEXITCODE) { throw "uv could not install Python 3.12." }
    $StagingVenv = Join-Path $Tmp '.venv'
    & $Uv venv -q --python 3.12 $StagingVenv
    if ($LASTEXITCODE) { throw "the Python environment could not be created." }
    & $Uv pip install -q --python (Join-Path $StagingVenv 'Scripts\python.exe') -r (Join-Path $App 'requirements.txt')
    if ($LASTEXITCODE) { throw "the dependencies could not be installed. Check your connection and run this again." }
    if (Test-Path $Venv) { Remove-Item -Recurse -Force $Venv }
    Move-Item $StagingVenv $Venv
    $Target = Join-Path $InstallDir 'app'
    if (Test-Path $Target) { Remove-Item -Recurse -Force $Target }
    Move-Item $App $Target

    Write-Host "  4/4  The sponsorscan command"
    # cmd misreads labels in a batch file without CRLF line endings.
    $Body = [IO.File]::ReadAllText((Join-Path $Target 'installer\sponsorscan.cmd')) -replace "`r?`n", "`r`n"
    [IO.File]::WriteAllText($Launcher, $Body)
    Copy-Item (Join-Path $Target 'updater.py') (Join-Path $Bin 'updater.py') -Force
    [IO.File]::WriteAllText((Join-Path $InstallDir '.sponsorscan-install.json'),
        ('{"last_check": ' + [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() + "}`n"))

    $UserPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    if (-not (($UserPath -split ';') -contains $Bin)) {
        $Parts = @($Bin) + @(($UserPath -split ';') | Where-Object { $_ })
        [Environment]::SetEnvironmentVariable('Path', ($Parts -join ';'), 'User')
    }
    $env:Path = "$Bin;$env:Path"
} catch {
    throw "sponsorscan could not be installed: $($_.Exception.Message)"
} finally {
    Remove-Item -Recurse -Force $Tmp -ErrorAction SilentlyContinue
    $ErrorActionPreference = $PrevErrorAction
    $ProgressPreference = $PrevProgress
    $env:UV_PYTHON_INSTALL_DIR = $PrevUvPy
    $env:UV_CACHE_DIR = $PrevUvCache
    $env:UV_PYTHON_PREFERENCE = $PrevUvPref
}

Write-Host ""
Write-Host "sponsorscan is installed in $InstallDir"
Write-Host "  Open it from a new terminal:          sponsorscan dashboard"
Write-Host "  It updates itself once a day. Undo:   sponsorscan update --undo"
Write-Host "  Something not working?               sponsorscan doctor"
if (-not $env:SPONSORSCAN_NO_START) {
    Write-Host ""
    Write-Host "Opening the dashboard. Press Ctrl+C to stop it."
    & $Launcher dashboard
}
