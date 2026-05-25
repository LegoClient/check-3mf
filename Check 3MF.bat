@echo off
:: By default this navigates to the folder the .bat file is in.
:: If you move this .bat to your Desktop, change the line below to
:: the full path of the folder where check_3mf.py is installed, e.g.:
::   cd /d "C:\Tools\check-3mf"
cd /d "%~dp0"

if "%~1"=="" goto ask

:: ── Drag-and-drop: file passed directly ─────────────────────────────────────
python check_3mf.py "%~1"
goto end

:: ── Double-clicked with no file: ask for path ───────────────────────────────
:ask
echo.
echo   ============================================================
echo     Bambu Lab 3MF Checker ^& Auto-Fixer
echo   ============================================================
echo.
echo   No file was dropped onto this shortcut.
echo.
echo   Paste your .3mf file path below and press Enter.
echo   Tip: drag the .3mf file into this window to paste its path.
echo.
set /p "FILEPATH=  Path: "

:: Strip any surrounding quotes the user may have included, then re-add them
:: so paths with spaces work whether or not the user quoted them.
set FILEPATH=%FILEPATH:"=%
if "%FILEPATH%"=="" (
    echo.
    echo   No path entered. Exiting.
    goto end
)

python check_3mf.py "%FILEPATH%"

:end
