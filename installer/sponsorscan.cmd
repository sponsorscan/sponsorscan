@echo off
rem The `sponsorscan` command of an installed copy, copied into bin\ by install.ps1.
rem
rem It runs sponsorscan from the install folder, so the database, profiles and
rem reports live there whichever folder it is started from. Once a day it lets
rem the updater prepare a newer commit of main in app.next\, which it swaps in
rem here, after Python has exited, because Windows will not rename a folder whose
rem files are open. The updater runs from its own copy in bin\, refreshed after
rem each update, so a version without a working updater can never stop the next
rem one. docs/REFERENCE.md#installed-copy has the details.
setlocal
for %%I in ("%~dp0..") do set "SPONSORSCAN_HOME=%%~fI"
set "UV_PYTHON_INSTALL_DIR=%SPONSORSCAN_HOME%\python"
set "UV_CACHE_DIR=%SPONSORSCAN_HOME%\cache"
cd /d "%SPONSORSCAN_HOME%" || exit /b 1
set "PY=%SPONSORSCAN_HOME%\.venv\Scripts\python.exe"
set "UPDATER=%SPONSORSCAN_HOME%\bin\updater.py"

if /i "%~1"=="update" goto update
if /i "%~1"=="uninstall" goto uninstall
if not defined SPONSORSCAN_NO_UPDATE "%PY%" "%UPDATER%" check 2>nul
call :swap
"%PY%" app\sponsorscan.py %*
exit /b %ERRORLEVEL%

:update
if /i "%~2"=="--undo" goto undo
"%PY%" "%UPDATER%" check --force || exit /b 1
call :swap
exit /b 0

:undo
if not exist app.previous (
  echo There is no earlier version to go back to. 1>&2
  exit /b 1
)
set /p CURRENT=<app\.sponsorscan-commit
"%PY%" "%UPDATER%" skip %CURRENT%
if exist app.undone rmdir /s /q app.undone
move app app.undone >nul || exit /b 1
move app.previous app >nul || (move app.undone app >nul & exit /b 1)
rmdir /s /q app.undone
set /p CURRENT=<app\.sponsorscan-commit
echo Back on %CURRENT:~0,7%. sponsorscan skips the version you undid and updates again when a newer one lands.
exit /b 0

:uninstall
set "ANSWER="
set /p "ANSWER=Remove sponsorscan from %SPONSORSCAN_HOME%? [y/N] "
if /i not "%ANSWER%"=="y" if /i not "%ANSWER%"=="yes" (
  echo Nothing was removed.
  exit /b 0
)
set "WIPE="
set /p "WIPE=Delete your data too (database, profiles, reports)? [y/N] "
if /i not "%WIPE%"=="y" if /i not "%WIPE%"=="yes" (
  "%PY%" "%UPDATER%" keep-data "%USERPROFILE%\sponsorscan-data" || exit /b 1
)
powershell -NoProfile -Command "$bin = Join-Path $env:SPONSORSCAN_HOME 'bin'; $p = [Environment]::GetEnvironmentVariable('Path', 'User'); [Environment]::SetEnvironmentVariable('Path', (($p -split ';') | Where-Object { $_ -and $_ -ne $bin }) -join ';', 'User')"
cd /d "%USERPROFILE%"
echo sponsorscan is uninstalled. Open a new terminal to drop it from PATH.
rem (goto) ends this batch file first, so the folder holding it can be deleted.
(goto) 2>nul & rmdir /s /q "%SPONSORSCAN_HOME%"

:swap
if not exist app.next\.sponsorscan-commit exit /b 0
if exist app.previous rmdir /s /q app.previous
move app app.previous >nul 2>nul || exit /b 0
move app.next app >nul 2>nul || (move app.previous app >nul & exit /b 0)
if exist app\updater.py copy /y app\updater.py "%UPDATER%" >nul
set /p CURRENT=<app\.sponsorscan-commit
echo Updated sponsorscan to %CURRENT:~0,7%.
exit /b 0
