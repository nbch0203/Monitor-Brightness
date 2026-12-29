@echo off
REM Genera en dist\ la version portable y el instalador.
REM El instalador necesita Inno Setup 6: winget install JRSoftware.InnoSetup
cd /d "%~dp0"
python -m pip install -r requirements.txt pyinstaller
if errorlevel 1 goto error
for /f "delims=" %%i in ('python -c "import customtkinter,os;print(os.path.dirname(customtkinter.__file__))"') do set "CTK=%%i"
for /f "delims=" %%i in ('python -c "import brillo;print(brillo.VERSION)"') do set "VERSION=%%i"
set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"

set COMUN=--noconfirm --clean --windowed --icon icono.ico --add-data "%CTK%;customtkinter" --add-data "icono.ico;." --hidden-import pystray._win32 --hidden-import win32timezone --hidden-import wmi brillo.py
python -m PyInstaller --onefile --name ControlDeBrillo-Portable %COMUN%
if errorlevel 1 goto error
REM El instalador lleva la version en carpeta: arranca antes que la de un solo archivo.
python -m PyInstaller --onedir --name "Control de Brillo" %COMUN%
if errorlevel 1 goto error
rmdir /s /q build
del "Control de Brillo.spec" ControlDeBrillo-Portable.spec
"%ISCC%" /Qp /DVersion=%VERSION% instalador.iss
if errorlevel 1 goto error

echo.
echo Listo: dist\ControlDeBrillo-Portable.exe y dist\ControlDeBrillo-Instalador.exe
pause
exit /b 0

:error
echo.
echo Algo fallo al compilar.
pause
exit /b 1
