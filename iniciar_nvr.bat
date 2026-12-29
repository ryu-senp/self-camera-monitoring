@echo off
setlocal

set "APP_DIR=%~dp0"
set "PYTHONW=%APP_DIR%.venv\Scripts\pythonw.exe"

if not exist "%PYTHONW%" goto missing_python

if not exist "%APP_DIR%main.py" (
    echo ERROR: No se encontro main.py en:
    echo   "%APP_DIR%"
    pause
    exit /b 1
)

start "" /B /D "%APP_DIR%" "%PYTHONW%" "%APP_DIR%main.py"
exit /b 0

:missing_python
echo ERROR: No se encontro Python 3.12 en:
echo   "%PYTHONW%"
pause
exit /b 1
