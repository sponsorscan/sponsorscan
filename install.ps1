# Installs SponsorScan for this user, with nothing to set up first:
#
#     powershell -ExecutionPolicy ByPass -c "irm https://sponsorscan.pages.dev/install.ps1 | iex"
#
# Everything goes into one folder: uv (Astral's Python installer) at a pinned
# version, the code of main's latest commit, Python 3.12 and the dependencies.
# It adds a `sponsorscan` command to PATH and opens the dashboard. On a copy that
# is already installed, it updates it instead. docs/REFERENCE.md#installed-copy
# describes the result.
#
# Environment variables:
#
# SPONSORSCAN_HOME      Where to install. Default: %USERPROFILE%\.sponsorscan
# SPONSORSCAN_SOURCE    A local checkout to install instead of downloading main (CI)
# SPONSORSCAN_NO_START  Set to 1 to finish without opening the dashboard
#
# Errors are thrown, not exited: pasted straight into a PowerShell window, `exit`
# would close the window, while a throw prints the message and returns.

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'  # the progress bar makes downloads crawl in PowerShell 5.1
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$UvVersion = '0.13.8'
$Repo = 'sponsorscan/sponsorscan'
$InstallDir = if ($env:SPONSORSCAN_HOME) { $env:SPONSORSCAN_HOME } else { Join-Path $env:USERPROFILE '.sponsorscan' }
$Bin = Join-Path $InstallDir 'bin'
$Launcher = Join-Path $Bin 'sponsorscan.cmd'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $InstallDir 'python'
$env:UV_CACHE_DIR = Join-Path $InstallDir 'cache'
$env:UV_PYTHON_PREFERENCE = 'only-managed'

if ((Test-Path (Join-Path $InstallDir 'app\.sponsorscan-commit')) -and -not $env:SPONSORSCAN_SOURCE) {
    Write-Host "SponsorScan is already installed in $InstallDir, so this updates it."
    & $Launcher update
    return
}

New-Item -ItemType Directory -Force -Path $Bin | Out-Null
# Inside the install folder, so the final move never crosses drives.
$Tmp = Join-Path $InstallDir ('.install-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $Tmp | Out-Null

try {
    Write-Host "Installing SponsorScan into $InstallDir"

    Write-Host "  1/4  uv $UvVersion"
    $env:UV_UNMANAGED_INSTALL = $Bin
    & powershell -NoProfile -ExecutionPolicy ByPass -Command "irm https://astral.sh/uv/$UvVersion/install.ps1 | iex" | Out-Null
    Remove-Item Env:UV_UNMANAGED_INSTALL
    $Uv = Join-Path $Bin 'uv.exe'
    if (-not (Test-Path $Uv)) {
        throw "uv could not be downloaded from astral.sh. If your network blocks it, install from source: https://github.com/$Repo#install-from-source"
    }

    Write-Host "  2/4  SponsorScan's code"
    $App = Join-Path $Tmp 'app'
    if ($env:SPONSORSCAN_SOURCE) {
        New-Item -ItemType Directory -Path $App | Out-Null
        Get-ChildItem -Force $env:SPONSORSCAN_SOURCE |
            Where-Object { $_.Name -notin @('.git', '.venv') -and $_.Extension -ne '.db' } |
            Copy-Item -Destination $App -Recurse -Force
        $Sha = 'local'
    } else {
        try {
            $Sha = (Invoke-RestMethod -UseBasicParsing -Headers @{ 'User-Agent' = 'sponsorscan-installer' } "https://api.github.com/repos/$Repo/commits/main").sha
            $Tarball = Join-Path $Tmp 'code.tar.gz'
            Invoke-WebRequest -UseBasicParsing "https://codeload.github.com/$Repo/tar.gz/$Sha" -OutFile $Tarball
        } catch {
            throw "the code could not be downloaded from GitHub ($($_.Exception.Message)). Check your connection and run this again."
        }
        tar -xzf $Tarball -C $Tmp
        if ($LASTEXITCODE) { throw "the code could not be unpacked. This needs Windows 10 (1803) or newer, which ships tar." }
        Rename-Item (Join-Path $Tmp "sponsorscan-$Sha") 'app'
    }
    [IO.File]::WriteAllText((Join-Path $App '.sponsorscan-commit'), "$Sha`n")

    Write-Host "  3/4  Python 3.12 and the dependencies"
    & $Uv python install 3.12 -q
    if ($LASTEXITCODE) { throw "uv could not install Python 3.12." }
    $Venv = Join-Path $InstallDir '.venv'
    if (Test-Path $Venv) { Remove-Item -Recurse -Force $Venv }
    & $Uv venv -q --python 3.12 $Venv
    if ($LASTEXITCODE) { throw "the Python environment could not be created." }
    & $Uv pip install -q --python (Join-Path $Venv 'Scripts\python.exe') -r (Join-Path $App 'requirements.txt')
    if ($LASTEXITCODE) { throw "the dependencies could not be installed. Check your connection and run this again." }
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
    throw "SponsorScan could not be installed: $($_.Exception.Message)"
} finally {
    Remove-Item -Recurse -Force $Tmp -ErrorAction SilentlyContinue
}

Write-Host ""
Write-Host "SponsorScan is installed in $InstallDir"
Write-Host "  Open it from a new terminal:          sponsorscan dashboard"
Write-Host "  It updates itself once a day. Undo:   sponsorscan update --undo"
Write-Host "  Something not working?               sponsorscan doctor"
if (-not $env:SPONSORSCAN_NO_START) {
    Write-Host ""
    Write-Host "Opening the dashboard. Press Ctrl+C to stop it."
    & $Launcher dashboard
}
