"""
Instala o desinstala Control de Brillo como app de Windows.

La app se lanza con pythonw.exe (firmado por la Python Software Foundation),
así Smart App Control no la bloquea como haría con un .exe propio sin firma.

Uso:
    python instalar.py              instala (o actualiza)
    python instalar.py --desinstalar
"""
import os
import shutil
import sys
from pathlib import Path

NOMBRE = "Control de Brillo"
ORIGEN = Path(__file__).resolve().parent
DESTINO = Path(os.environ["LOCALAPPDATA"]) / "Programs" / NOMBRE
ARCHIVOS = ["brillo.py", "icono.ico"]
APP_ID = "ControlBrillo.App"  # debe coincidir con APP_ID en brillo.py


def _shell():
    import win32com.client
    return win32com.client.Dispatch("WScript.Shell")


def _carpetas_accesos() -> list[Path]:
    sh = _shell()
    return [
        Path(sh.SpecialFolders("Programs")),   # menú Inicio
        Path(sh.SpecialFolders("Desktop")),    # escritorio
        Path(sh.SpecialFolders("Startup")),    # inicio con Windows (lo crea la app)
    ]


def _pythonw() -> Path:
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    return pyw if pyw.exists() else exe


def crear_acceso(ruta_lnk: Path, script: Path, icono: Path) -> None:
    lnk = _shell().CreateShortCut(str(ruta_lnk))
    lnk.TargetPath = str(_pythonw())
    lnk.Arguments = f'"{script}"'
    lnk.WorkingDirectory = str(script.parent)
    lnk.IconLocation = str(icono)
    lnk.Description = "Ajusta el brillo de tus monitores"
    lnk.save()
    # Misma identidad que la ventana (brillo.APP_ID): así la barra de tareas agrupa
    # la app abierta con el anclado y usa este icono en vez del de Python.
    import pythoncom
    from win32com.propsys import propsys, pscon
    from win32com.shell import shellcon
    store = propsys.SHGetPropertyStoreFromParsingName(
        str(ruta_lnk), None, shellcon.GPS_READWRITE, propsys.IID_IPropertyStore)
    store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(APP_ID, pythoncom.VT_LPWSTR))
    store.Commit()


def _anclados_rotos() -> list[Path]:
    """Anclados a la barra creados desde la ventana: llevan nuestro APP_ID pero no el script."""
    from win32com.propsys import propsys, pscon
    from win32com.shell import shellcon
    carpeta = Path(os.environ["APPDATA"]) / "Microsoft/Internet Explorer/Quick Launch/User Pinned/TaskBar"
    rotos = []
    for lnk in carpeta.glob("*.lnk"):
        try:
            store = propsys.SHGetPropertyStoreFromParsingName(
                str(lnk), None, shellcon.GPS_DEFAULT, propsys.IID_IPropertyStore)
            if store.GetValue(pscon.PKEY_AppUserModel_ID).GetValue() == APP_ID:
                rotos.append(lnk)
        except Exception:
            pass
    return rotos


def instalar() -> None:
    DESTINO.mkdir(parents=True, exist_ok=True)
    for nombre in ARCHIVOS:
        shutil.copy2(ORIGEN / nombre, DESTINO / nombre)

    script, icono = DESTINO / "brillo.py", DESTINO / "icono.ico"
    inicio, escritorio, _ = _carpetas_accesos()
    for carpeta in (inicio, escritorio):
        crear_acceso(carpeta / f"{NOMBRE}.lnk", script, icono)
    for anclado in _anclados_rotos():
        crear_acceso(anclado, script, icono)
        print(f"Reparado el anclado de la barra de tareas: {anclado.name}")

    # Que el Explorador recargue los iconos en caché (si no, el anclado sigue con el de Python).
    from win32com.shell import shell, shellcon
    shell.SHChangeNotify(shellcon.SHCNE_ASSOCCHANGED, shellcon.SHCNF_IDLIST, None, None)

    print(f"Instalado en: {DESTINO}")
    print("Accesos directos creados en el menú Inicio y en el escritorio.")


def desinstalar() -> None:
    for carpeta in _carpetas_accesos():
        (carpeta / f"{NOMBRE}.lnk").unlink(missing_ok=True)
    shutil.rmtree(DESTINO, ignore_errors=True)
    print("Control de Brillo desinstalado.")


if __name__ == "__main__":
    if "--desinstalar" in sys.argv:
        desinstalar()
    else:
        instalar()
