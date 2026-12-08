@echo off
cd /d "%~dp0"
echo Instalando dependencias...
python -m pip install -r requirements.txt
if errorlevel 1 goto error
echo.
python instalar.py
if errorlevel 1 goto error
echo.
echo Listo. Abre "Control de Brillo" desde el menu Inicio o el escritorio.
pause
exit /b 0

:error
echo.
echo Algo fallo. Revisa que Python este instalado y en el PATH.
pause
exit /b 1
