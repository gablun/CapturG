@echo off
setlocal
cd /d "%~dp0"

where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw "%~dp0CapturG.pyw" %*
    exit /b 0
)

where pyw >nul 2>nul
if %errorlevel%==0 (
    start "" pyw -3 "%~dp0CapturG.pyw" %*
    exit /b 0
)

where python >nul 2>nul
if %errorlevel%==0 (
    start "" python "%~dp0capturg_app.py" %*
    exit /b 0
)

echo.
echo [CapturG] No se encontro Python 3 en este equipo Windows.
echo Instala Python 3 desde https://www.python.org/downloads/windows/
echo (marca la casilla "Add python.exe to PATH") y vuelve a ejecutar este archivo.
echo.
pause
exit /b 1
