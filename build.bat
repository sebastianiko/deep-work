@echo off
rem Baut Deep Work komplett: Umgebung, Tests, DeepWork.exe und den Installer in dist
rem Aufruf per Doppelklick; "build.bat nopause" wartet am Ende nicht auf eine Taste.
setlocal
cd /d "%~dp0"
set "PYTHONDONTWRITEBYTECODE=1"
set "PY=.venv\Scripts\python.exe"

if not exist "%PY%" (
    echo [1/4] Build-Umgebung anlegen ...
    py -m venv .venv || goto :error
) else echo [1/4] Build-Umgebung pruefen ...
"%PY%" -m pip install -q --disable-pip-version-check -r requirements.txt || goto :error

echo [2/4] Tests ...
"%PY%" -m unittest || goto :error

echo [3/4] DeepWork.exe bauen ...
"%PY%" -m PyInstaller --noconfirm --clean --log-level WARN --windowed --onedir --name DeepWork ^
    --icon "%~dp0icon.ico" --version-file "%~dp0version_info.txt" ^
    --add-data "%~dp0icon.ico;." --add-data "%~dp0ui;ui" --add-data "%~dp0version_info.txt;." ^
    --distpath build\dist --workpath build\work --specpath build DeepWork.pyw || goto :error

echo [4/4] Installer bauen ...
set "ISCC="
for %%P in ("%LOCALAPPDATA%\Programs\Inno Setup 6" "%ProgramFiles(x86)%\Inno Setup 6" "%ProgramFiles%\Inno Setup 6") do (
    if exist "%%~P\ISCC.exe" set "ISCC=%%~P\ISCC.exe"
)
if not defined ISCC (
    echo Inno Setup 6 fehlt. Installieren mit:  winget install JRSoftware.InnoSetup
    goto :error
)
"%ISCC%" /Q installer.iss || goto :error

echo.
echo Fertig, der Installer liegt in %~dp0dist
if /i not "%~1"=="nopause" pause
exit /b 0

:error
echo.
echo FEHLER: Der Build wurde abgebrochen.
if /i not "%~1"=="nopause" pause
exit /b 1
