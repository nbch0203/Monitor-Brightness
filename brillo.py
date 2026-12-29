"""
Control de Brillo - ajusta el brillo de los monitores externos por DDC/CI
y de la pantalla integrada (portátiles) por WMI.
"""
import json
import math
import os
import re
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import customtkinter as ctk
from monitorcontrol import get_monitors

APP_NAME = "Control de Brillo"
APP_ID = "ControlBrillo.App"     # también es el AppMutex de instalador.iss
VERSION = "1.1.1"                # al subirla, añade su sección en CHANGELOG.md
ICONO = Path(__file__).resolve().with_name("icono.ico")
CONFIG_PATH = Path(os.environ.get("APPDATA", Path.home())) / "ControlBrillo" / "config.json"

# Identidad propia en la barra de tareas (si no, Windows la agrupa como "Python").
try:
    import ctypes
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
except Exception:
    pass


# -------------------------------------------------------- instancia única ---
def instancia_unica() -> int | None:
    """
    Devuelve el evento con el que otras aperturas piden mostrar la ventana, o None
    si la app ya estaba abierta (en ese caso ya se le ha avisado).
    """
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateEventW.restype = k32.CreateMutexW.restype = wintypes.HANDLE
    k32.SetEvent.argtypes = [wintypes.HANDLE]
    # El evento va antes que el mutex: así existe siempre que alguien vea el mutex ocupado.
    evento = k32.CreateEventW(None, False, False, f"{APP_ID}.mostrar")
    ctypes.set_last_error(0)
    k32.CreateMutexW(None, False, APP_ID)
    if ctypes.get_last_error() in (183, 5):     # ya existe / existe pero es de un proceso admin
        ctypes.windll.user32.AllowSetForegroundWindow(-1)   # deja que la otra pase al frente
        if evento:
            k32.SetEvent(evento)
        return None
    return evento


def esperar_avisos(evento: int, avisar) -> None:
    """Llama a avisar() cada vez que se intenta abrir la app otra vez."""
    from ctypes import wintypes
    esperar = ctypes.WinDLL("kernel32").WaitForSingleObject
    esperar.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    while esperar(evento, 0xFFFFFFFF) == 0:
        avisar()


# --------------------------------------------------------- inicio Windows ---
def _acceso_inicio() -> Path | None:
    try:
        import pythoncom
        pythoncom.CoInitialize()
        import win32com.client
        sh = win32com.client.Dispatch("WScript.Shell")
        return Path(sh.SpecialFolders("Startup")) / f"{APP_NAME}.lnk"
    except Exception:
        return None


def inicio_con_windows() -> bool:
    ruta = _acceso_inicio()
    return bool(ruta and ruta.exists())


def set_inicio_con_windows(activar: bool) -> None:
    ruta = _acceso_inicio()
    if not ruta:
        return
    if not activar:
        ruta.unlink(missing_ok=True)
        return
    import win32com.client
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    script = Path(__file__).resolve()
    icono = ICONO
    if getattr(sys, "frozen", False):       # .exe: __file__ apunta a una carpeta interna
        pyw = script = icono = exe
    lnk = win32com.client.Dispatch("WScript.Shell").CreateShortCut(str(ruta))
    lnk.TargetPath = str(pyw if pyw.exists() else exe)
    lnk.Arguments = "" if script == exe else f'"{script}"'
    lnk.WorkingDirectory = str(script.parent)
    if icono.exists():
        lnk.IconLocation = str(icono)
    lnk.save()
PRESETS_DEFAULT = {"Noche": 15, "Trabajo": 50, "Día": 85}


# ---------------------------------------------------------------- backend ---
@dataclass
class Pantalla:
    nombre: str
    tipo: str                     # "ddc" | "wmi"
    handle: object = None         # monitorcontrol.Monitor o métodos WMI
    lectura: object = None        # objeto WMI de lectura (solo tipo wmi)
    brillo: int | None = None
    ok: bool = True
    lock: threading.Lock = field(default_factory=threading.Lock)

    def leer(self) -> int | None:
        with self.lock:
            try:
                if self.tipo == "ddc":
                    with self.handle:
                        self.brillo = int(self.handle.get_luminance())
                else:
                    self.brillo = int(self.lectura.CurrentBrightness)
                self.ok = True
            except Exception:
                self.ok = False
            return self.brillo

    def escribir(self, valor: int) -> bool:
        valor = max(0, min(100, int(valor)))
        with self.lock:
            for _ in range(3):
                try:
                    if self.tipo == "ddc":
                        with self.handle:
                            self.handle.set_luminance(valor)
                    else:
                        self.handle.WmiSetBrightness(0, valor)
                    self.brillo = valor
                    self.ok = True
                    return True
                except Exception:
                    time.sleep(0.15)
            self.ok = False
            return False


def _nombres_wmi() -> list[str | None]:
    """
    Nombre de cada monitor físico en el MISMO orden que monitorcontrol.get_monitors()
    (EnumDisplayMonitors → monitores físicos de cada uno).

    No vale coger WmiMonitorID por posición: incluye monitores desactivados (p. ej. una
    tele conectada pero apagada en Windows) y su orden no coincide, así que los nombres
    salían cambiados. Aquí se empareja cada pantalla activa con su entrada WMI por el
    identificador de dispositivo (DISPLAY\\HPN3B38\\7&...&UID256).
    """
    import ctypes
    from ctypes import wintypes

    # Nombre amigable por instancia WMI, normalizada: "display\hpn3b38\7&...&uid256"
    por_instancia: dict[str, str] = {}
    try:
        import wmi
        for m in wmi.WMI(namespace="root\\wmi").WmiMonitorID():
            n = "".join(chr(c) for c in (m.UserFriendlyName or []) if c).strip()
            inst = (m.InstanceName or "").lower()
            if inst.endswith("_0"):
                inst = inst[:-2]
            if n:
                por_instancia[inst] = n
    except Exception:
        pass

    class MONITORINFOEX(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD),
                    ("szDevice", wintypes.WCHAR * 32)]

    class DISPLAY_DEVICE(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("DeviceName", wintypes.WCHAR * 32),
                    ("DeviceString", wintypes.WCHAR * 128), ("StateFlags", wintypes.DWORD),
                    ("DeviceID", wintypes.WCHAR * 128), ("DeviceKey", wintypes.WCHAR * 128)]

    user32, dxva2 = ctypes.windll.user32, ctypes.windll.dxva2
    hmonitores: list = []
    PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                              ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    cb = PROC(lambda hm, hdc, r, p: hmonitores.append(hm) or True)
    user32.EnumDisplayMonitors(None, None, cb, 0)

    nombres: list[str | None] = []
    for hm in hmonitores:
        n_fisicos = wintypes.DWORD(0)
        if not dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(hm, ctypes.byref(n_fisicos)):
            continue
        nombre = None
        info = MONITORINFOEX()
        info.cbSize = ctypes.sizeof(info)
        if user32.GetMonitorInfoW(hm, ctypes.byref(info)):
            dd = DISPLAY_DEVICE()
            dd.cb = ctypes.sizeof(dd)
            # Flag 1 = EDD_GET_DEVICE_INTERFACE_NAME → \\?\DISPLAY#HPN3B38#7&...&UID256#{guid}
            if user32.EnumDisplayDevicesW(info.szDevice, 0, ctypes.byref(dd), 1):
                partes = dd.DeviceID.lower().lstrip("\\?").split("#")
                if len(partes) >= 3:
                    nombre = por_instancia.get("\\".join(partes[:3]))
        nombres.extend([nombre] * n_fisicos.value)
    return nombres


def _com_en_este_hilo() -> None:
    """WMI y los accesos directos usan COM, que hay que inicializar en cada hilo."""
    try:
        import pythoncom
        pythoncom.CoInitialize()
    except Exception:
        pass


def detectar_pantallas() -> list[Pantalla]:
    _com_en_este_hilo()
    pantallas: list[Pantalla] = []

    # Pantalla integrada (portátiles) vía WMI
    try:
        import wmi
        w = wmi.WMI(namespace="root\\wmi")
        metodos = w.WmiMonitorBrightnessMethods()
        for i, b in enumerate(w.WmiMonitorBrightness()):
            p = Pantalla(nombre="Pantalla integrada", tipo="wmi",
                         handle=metodos[i], lectura=b)
            p.brillo = int(b.CurrentBrightness)
            pantallas.append(p)
    except Exception:
        pass

    # Monitores externos vía DDC/CI
    nombres = _nombres_wmi()
    for i, m in enumerate(get_monitors()):
        # El nombre sale de Windows (WMI); pedirlo por DDC/CI tarda varios segundos.
        nombre = (nombres[i] if i < len(nombres) else None) or f"Monitor {i + 1}"
        p = Pantalla(nombre=nombre, tipo="ddc", handle=m)
        p.leer()
        pantallas.append(p)

    return pantallas


# ------------------------------------------------- sombras (gamma ramp) ---
# Negativo = negros más profundos, positivo = más detalle en sombras.
SOMBRAS_PRESETS = {"Negro profundo": -50, "Off": 0, "Ver sombras": 35}
SOMBRAS_ULTIMO_DEFAULT = -50
BRILLO_JUEGO_DEFAULT = 20   # brillo de los monitores en el modo juego oscuro
HOTKEY_SOMBRAS = "Ctrl+Alt+S"
PASO_BRILLO_ATAJO = 5        # Ctrl+Alt+↑/↓
PASO_NEGROS_ATAJO = 5        # Ctrl+Alt+←/→


class Sombras:
    """
    Cambia la curva de los tonos oscuros con la tabla gamma de la GPU (SetDeviceGammaRamp).

    La curva es x + (x^g - x)·(1-x)², con nivel de -100 a 100:
    - nivel < 0 (g > 1): los grises casi negros bajan hacia el negro. En un IPS el negro
      puro ya es lo más oscuro que da el panel, así que lo que se gana es que los
      "negros" grisáceos de muchos juegos pasen a ser negro de verdad.
    - nivel > 0 (g < 1): los grises casi negros suben (más detalle en sombras).
    En ambos casos el negro y el blanco puros no se mueven y los medios/altos casi no
    cambian, así la imagen no se lava ni se oscurece entera.
    Windows o el driver pueden resetear la tabla (cambio de resolución, juego a
    pantalla completa exclusiva, Adrenalin...), por eso se vuelve a aplicar sola.
    """

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self._ct, self._wt = ctypes, wintypes
        self.gdi = ctypes.windll.gdi32
        self.gdi.CreateDCW.restype = wintypes.HDC
        self.gdi.CreateDCW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR,
                                       wintypes.LPCWSTR, ctypes.c_void_p]
        self.gdi.DeleteDC.argtypes = [wintypes.HDC]
        self.gdi.SetDeviceGammaRamp.argtypes = [wintypes.HDC, ctypes.c_void_p]
        self.gdi.GetDeviceGammaRamp.argtypes = [wintypes.HDC, ctypes.c_void_p]
        self._Ramp = (wintypes.WORD * 256) * 3
        self.nivel = 0
        self._rampa = self._crear_rampa(0)
        self._lock = threading.Lock()
        self.ok = True

    def _crear_rampa(self, nivel: int):
        nivel = max(-100, min(100, nivel))
        # -100 → g 2.2 (negros más profundos) · 0 → 1.0 (off) · 100 → 0.5 (más detalle)
        g = 1.0 - 0.5 * nivel / 100 if nivel >= 0 else 1.0 + 1.2 * (-nivel) / 100
        r = self._Ramp()
        prev = 0
        for i in range(256):
            x = i / 255
            y = x + (x ** g - x) * (1 - x) ** 2
            v = max(prev, min(65535, int(round(y * 65535))))
            prev = v
            for c in range(3):
                r[c][i] = v
        return r

    def _pantallas(self) -> list[str]:
        ct, wt = self._ct, self._wt

        class DD(ct.Structure):
            _fields_ = [("cb", wt.DWORD), ("DeviceName", wt.WCHAR * 32),
                        ("DeviceString", wt.WCHAR * 128), ("StateFlags", wt.DWORD),
                        ("DeviceID", wt.WCHAR * 128), ("DeviceKey", wt.WCHAR * 128)]
        nombres, i = [], 0
        while True:
            d = DD()
            d.cb = ct.sizeof(d)
            if not ct.windll.user32.EnumDisplayDevicesW(None, i, ct.byref(d), 0):
                break
            if d.StateFlags & 0x1:                       # conectada al escritorio
                nombres.append(d.DeviceName)
            i += 1
        return nombres

    def _escribir(self, rampa, solo_si_distinta: bool) -> bool:
        ok_alguna = False
        for dev in self._pantallas():
            hdc = self.gdi.CreateDCW(dev, None, None, None)
            if not hdc:
                continue
            try:
                if solo_si_distinta:
                    actual = self._Ramp()
                    if (self.gdi.GetDeviceGammaRamp(hdc, self._ct.byref(actual))
                            and bytes(actual) == bytes(rampa)):
                        ok_alguna = True
                        continue
                if self.gdi.SetDeviceGammaRamp(hdc, self._ct.byref(rampa)):
                    ok_alguna = True
            finally:
                self.gdi.DeleteDC(hdc)
        return ok_alguna

    def aplicar(self, nivel: int) -> bool:
        with self._lock:
            self.nivel = max(-100, min(100, int(nivel)))
            self._rampa = self._crear_rampa(self.nivel)
            self.ok = self._escribir(self._rampa, solo_si_distinta=False)
            return self.ok

    def mantener(self) -> None:
        """Re-aplica la curva si alguien la ha reseteado (solo si está activa)."""
        with self._lock:
            if self.nivel != 0:
                self._escribir(self._rampa, solo_si_distinta=True)

    def restaurar(self) -> None:
        with self._lock:
            self._escribir(self._crear_rampa(0), solo_si_distinta=False)


def registrar_atajos(atajos: list[tuple[str, int, bool, object]]) -> list[str]:
    """
    Registra atajos globales Ctrl+Alt+<tecla> (funcionan dentro de los juegos).
    atajos: (nombre, código de tecla virtual, permitir repetición al mantener, callback).
    Devuelve los nombres que no se pudieron registrar (ya usados por otra app).
    """
    import ctypes
    from ctypes import wintypes
    fallidos: list[str] = []
    listo = threading.Event()

    def bucle():
        user32 = ctypes.windll.user32
        MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, WM_HOTKEY = 0x1, 0x2, 0x4000, 0x0312
        callbacks = {}
        for i, (nombre, vk, repetir, cb) in enumerate(atajos, start=1):
            mods = MOD_ALT | MOD_CONTROL | (0 if repetir else MOD_NOREPEAT)
            if user32.RegisterHotKey(None, i, mods, vk):
                callbacks[i] = cb
            else:
                fallidos.append(nombre)
        listo.set()
        if not callbacks:
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam in callbacks:
                callbacks[msg.wParam]()

    threading.Thread(target=bucle, daemon=True).start()
    listo.wait(2)
    return fallidos


# ------------------------------------------------ modo trabajo (el sol) ---
# Ventana y monitor del usuario: se cambian en config.json → "trabajo". El sitio se pone
# con el botón 📍; no pongas aquí el tuyo, que el código es público.
TRABAJO_DEFAULT = {
    "lat": 40.4168,                        # centro de Madrid (Puerta del Sol)
    "lon": -3.7038,
    "ventana_azimut": 171,                 # hacia dónde da la ventana (171° ≈ sur)
    "mirada_azimut": 78,                   # hacia dónde miras al mirar el monitor (≈ este)
    "noche": 35,                           # brillo con la luz de la habitación, sin sol
    "dia": 55,                             # brillo de día con luz difusa
    "sol": 85,                             # brillo con el sol entrando y dando en la pantalla
}
INTERVALO_TRABAJO_MS = 60_000


def leer_coordenadas(texto: str) -> tuple[float, float] | None:
    """«40.4, -3.7» (como las copia Google Maps) → (lat, lon), o None si no son válidas."""
    num = r"([+-]?\d+(?:\.\d+)?)"
    m = re.fullmatch(rf"\s*{num}\s*[,;\s]\s*{num}\s*", texto)
    if not m:
        return None
    lat, lon = float(m[1]), float(m[2])
    return (lat, lon) if abs(lat) <= 90 and abs(lon) <= 180 else None


def posicion_sol(lat: float, lon: float, cuando=None) -> tuple[float, float]:
    """(elevación, azimut) del sol en grados; azimut desde el norte en sentido horario."""
    from datetime import datetime, timezone
    cuando = cuando or datetime.now(timezone.utc)
    d = (cuando - datetime(2000, 1, 1, 12, tzinfo=timezone.utc)).total_seconds() / 86400
    g = math.radians((357.529 + 0.98560028 * d) % 360)
    q = (280.459 + 0.98564736 * d) % 360
    lam = math.radians((q + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g)) % 360)
    e = math.radians(23.439 - 0.00000036 * d)
    ra = math.atan2(math.cos(e) * math.sin(lam), math.cos(lam))
    dec = math.asin(math.sin(e) * math.sin(lam))
    gmst = (18.697374558 + 24.06570982441908 * d) % 24
    ha = math.radians((gmst * 15 + lon) % 360) - ra
    la = math.radians(lat)
    elev = math.degrees(math.asin(math.sin(la) * math.sin(dec)
                                  + math.cos(la) * math.cos(dec) * math.cos(ha)))
    az = (math.degrees(math.atan2(math.sin(ha), math.cos(ha) * math.sin(la)
                                  - math.tan(dec) * math.cos(la))) + 180) % 360
    return elev, az


def _rumbo(az: float) -> str:
    return ["N", "NE", "E", "SE", "S", "SO", "O", "NO"][int((az + 22.5) % 360 // 45)]


def brillo_trabajo(t: dict, cuando=None) -> tuple[int, str]:
    """
    Brillo recomendado para trabajar según dónde está el sol respecto a la ventana y
    a la pantalla, y un texto que lo explica. Sin sensor de luz no se sabe si está
    nublado o con la persiana bajada: para eso está el ajuste personal (lo que el
    usuario corrige a mano se suma siempre).
    """
    elev, az = posicion_sol(t["lat"], t["lon"], cuando)

    def cos_dif(a, b):
        return math.cos(math.radians((a - b + 180) % 360 - 180))

    def suave(x, a, b):
        x = max(0.0, min(1.0, (x - a) / (b - a)))
        return x * x * (3 - 2 * x)

    # Luz difusa del día: de noche cerrada (-6°, fin del crepúsculo) a pleno día (~20°).
    base = t["noche"] + (t["dia"] - t["noche"]) * suave(elev, -6, 20)
    # Sol directo por la ventana: cuanto más de frente a la ventana y más bajo (sin llegar
    # al horizonte), más entra en la habitación. Si además viene desde el lado hacia el que
    # mira la pantalla, ilumina/refleja en ella: es lo que más lava la imagen.
    entra = max(0.0, cos_dif(az, t["ventana_azimut"])) * math.cos(math.radians(max(elev, 0)))
    entra *= suave(elev, 0, 8)
    cara_pantalla = (t["mirada_azimut"] + 180) % 360
    en_pantalla = entra * max(0.0, cos_dif(az, cara_pantalla))
    factor = min(1.0, 0.4 * entra + 0.6 * en_pantalla)
    valor = round(base + (t["sol"] - t["dia"]) * factor)

    if elev < -6:
        texto = "Noche"
    elif elev < 0:
        texto = "Crepúsculo"
    elif en_pantalla > 0.25:
        texto = f"Sol {elev:.0f}° al {_rumbo(az)}: entra y da hacia la pantalla"
    elif entra > 0.15:
        texto = f"Sol {elev:.0f}° al {_rumbo(az)}: entra por la ventana"
    else:
        texto = f"Día, sol {elev:.0f}° al {_rumbo(az)} (no entra directo)"
    return valor, texto


# ----------------------------------------------------------------- config ---
def cargar_config() -> dict:
    try:
        cfg = json.loads(CONFIG_PATH.read_text("utf-8"))
        cfg.setdefault("presets", dict(PRESETS_DEFAULT))
        cfg.setdefault("tema", "dark")
        cfg.setdefault("sombras", 0)
        cfg.setdefault("negros_ultimo", SOMBRAS_ULTIMO_DEFAULT)
        cfg.setdefault("brillo_juego", BRILLO_JUEGO_DEFAULT)
        _defaults_trabajo(cfg)
        return cfg
    except Exception:
        return _defaults_trabajo(
            {"presets": dict(PRESETS_DEFAULT), "tema": "dark",
             "sombras": 0, "negros_ultimo": SOMBRAS_ULTIMO_DEFAULT,
             "brillo_juego": BRILLO_JUEGO_DEFAULT})


def _defaults_trabajo(cfg: dict) -> dict:
    t = cfg.setdefault("trabajo", {})
    for k, v in TRABAJO_DEFAULT.items():
        if t.get(k) is None:               # la 1.1.0 guardaba la ubicación vacía
            t[k] = v
    cfg.setdefault("trabajo_auto", True)
    cfg.setdefault("trabajo_ajuste", 0)            # corrección manual para todos
    cfg.setdefault("trabajo_ajuste_monitor", {})   # corrección manual por monitor
    return cfg


def guardar_config(cfg: dict) -> None:
    try:
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), "utf-8")
    except Exception:
        pass


# --------------------------------------------------------------------- UI ---
class FilaMonitor(ctk.CTkFrame):
    def __init__(self, master, pantalla: Pantalla, on_change, on_usuario=None):
        super().__init__(master, corner_radius=12)
        self.pantalla = pantalla
        self.on_change = on_change
        self.on_usuario = on_usuario     # el usuario ha movido este deslizador a mano
        self._job = None
        self._enviando = False
        self._pendiente = None

        self.grid_columnconfigure(1, weight=1)

        icono = "💻" if pantalla.tipo == "wmi" else "🖥"
        self.lbl_nombre = ctk.CTkLabel(self, text=f"{icono}  {pantalla.nombre}",
                                       font=ctk.CTkFont(size=15, weight="bold"), anchor="w")
        self.lbl_nombre.grid(row=0, column=0, columnspan=2, sticky="w", padx=14, pady=(10, 0))

        self.lbl_valor = ctk.CTkLabel(self, text="--", width=48,
                                      font=ctk.CTkFont(size=18, weight="bold"))
        self.lbl_valor.grid(row=0, column=2, rowspan=2, padx=(0, 14))

        self.slider = ctk.CTkSlider(self, from_=0, to=100, number_of_steps=100,
                                    command=self._al_mover)
        self.slider.grid(row=1, column=0, columnspan=2, sticky="ew", padx=14, pady=(6, 4))

        self.lbl_estado = ctk.CTkLabel(self, text="", font=ctk.CTkFont(size=11),
                                       text_color="gray", anchor="w", justify="left")
        self.lbl_estado.grid(row=2, column=0, columnspan=3, sticky="w", padx=14, pady=(0, 8))

        self.refrescar()

    def refrescar(self):
        p = self.pantalla
        if p.ok and p.brillo is not None:
            self.slider.configure(state="normal")
            self.slider.set(p.brillo)
            self.lbl_valor.configure(text=f"{p.brillo}%")
            self.lbl_estado.configure(
                text="DDC/CI" if p.tipo == "ddc" else "Pantalla integrada (WMI)",
                text_color="gray")
        else:
            self.slider.set(0)
            self.slider.configure(state="disabled")
            self.lbl_valor.configure(text="—")
            self.lbl_estado.configure(
                text=("No responde. Posibles causas:\n"
                      "• HDR activado en Windows (Win+Alt+B lo desactiva, luego pulsa ⟳)\n"
                      "• DDC/CI desactivado en el menú (OSD) del monitor\n"
                      "• Cable o adaptador que no pasa DDC/CI"),
                text_color="#e07a5f")

    def set_valor(self, valor: int):
        if not self.pantalla.ok:
            return
        self.slider.set(valor)
        self.lbl_valor.configure(text=f"{int(valor)}%")
        self._programar_envio(int(valor))

    def _al_mover(self, valor):
        self.lbl_valor.configure(text=f"{int(valor)}%")
        self._programar_envio(int(valor))
        if self.on_usuario:
            self.on_usuario(self, int(valor))
        self.on_change()

    def _programar_envio(self, valor: int):
        """Debounce: espera 120 ms sin cambios antes de enviar al monitor."""
        self._pendiente = valor
        if self._job:
            self.after_cancel(self._job)
        self._job = self.after(120, self._enviar)

    def _enviar(self):
        self._job = None
        if self._enviando:
            self._job = self.after(100, self._enviar)
            return
        valor, self._pendiente = self._pendiente, None
        if valor is None:
            return
        self._enviando = True

        def trabajo():
            ok = self.pantalla.escribir(valor)
            self.after(0, lambda: self._fin_envio(ok))
        threading.Thread(target=trabajo, daemon=True).start()

    def _fin_envio(self, ok):
        self._enviando = False
        if not ok:
            self.refrescar()
            self.on_change()
        elif self._pendiente is not None:
            self._enviar()


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.cfg = cargar_config()
        ctk.set_appearance_mode(self.cfg.get("tema", "dark"))
        ctk.set_default_color_theme("blue")

        self.title(APP_NAME)
        if ICONO.exists():
            # customtkinter pone su propio icono tras ~200 ms; lo sustituimos después.
            self.after(300, lambda: self.iconbitmap(str(ICONO)))
        self.geometry("460x820")
        self.minsize(400, 600)
        self.pantallas: list[Pantalla] = []
        self.filas: list[FilaMonitor] = []
        self._tray = None
        self._sincronizando = False
        self._job_sombras = None
        # Brillo de cada monitor antes de entrar en el modo juego oscuro (None = no activo)
        self._brillo_guardado: dict[str, int] | None = None
        self._job_guardar = None
        self._modelo_trabajo = None       # último brillo calculado por el modo trabajo
        try:
            self.sombras = Sombras()
        except Exception:
            self.sombras = None

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        # Cabecera
        cab = ctk.CTkFrame(self, fg_color="transparent")
        cab.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 4))
        cab.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(cab, text="☀  Control de Brillo",
                     font=ctk.CTkFont(size=22, weight="bold")).grid(row=0, column=0, sticky="w")
        self.btn_tema = ctk.CTkButton(
            cab, text="🌙" if self.cfg["tema"] == "dark" else "☀", width=36,
            command=self._toggle_tema)
        self.btn_tema.grid(row=0, column=1, padx=(0, 6))
        self.btn_refrescar = ctk.CTkButton(cab, text="⟳", width=36, command=self.detectar)
        self.btn_refrescar.grid(row=0, column=2)

        # Control maestro
        maestro = ctk.CTkFrame(self, corner_radius=12)
        maestro.grid(row=1, column=0, sticky="ew", padx=16, pady=6)
        maestro.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(maestro, text="Todos los monitores",
                     font=ctk.CTkFont(size=14, weight="bold"), anchor="w"
                     ).grid(row=0, column=0, sticky="w", padx=14, pady=(10, 0))
        self.lbl_maestro = ctk.CTkLabel(maestro, text="--", width=48,
                                        font=ctk.CTkFont(size=18, weight="bold"))
        self.lbl_maestro.grid(row=0, column=1, rowspan=2, padx=(0, 14))
        self.slider_maestro = ctk.CTkSlider(maestro, from_=0, to=100, number_of_steps=100,
                                            command=self._maestro_movido)
        self.slider_maestro.grid(row=1, column=0, sticky="ew", padx=14, pady=(6, 8))

        presets = ctk.CTkFrame(maestro, fg_color="transparent")
        presets.grid(row=2, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 6))
        self.botones_preset = []
        for i, (nombre, valor) in enumerate(self.cfg["presets"].items()):
            presets.grid_columnconfigure(i, weight=1)
            es_trabajo = nombre == "Trabajo"
            b = ctk.CTkButton(presets, text=f"{nombre}\n{'auto ☀' if es_trabajo else f'{valor}%'}",
                              height=44,
                              fg_color=("gray80", "gray25"), text_color=("black", "white"),
                              hover_color=("gray70", "gray35"),
                              command=lambda n=nombre, v=valor: self._pulsar_preset(n, v))
            b.grid(row=0, column=i, sticky="ew", padx=4)
            if not es_trabajo:
                b.bind("<Button-3>", lambda e, n=nombre: self._guardar_preset(n))
            self.botones_preset.append((nombre, b))
        ctk.CTkLabel(maestro, text="Clic derecho en Noche/Día para guardar el brillo actual",
                     font=ctk.CTkFont(size=11), text_color="gray"
                     ).grid(row=3, column=0, columnspan=2, padx=14, pady=(0, 2), sticky="w")

        self.var_trabajo = ctk.BooleanVar(value=bool(self.cfg.get("trabajo_auto", True)))
        ctk.CTkSwitch(maestro, text="Modo trabajo automático (sol y ventana)",
                      variable=self.var_trabajo, command=self._switch_trabajo,
                      font=ctk.CTkFont(size=12)
                      ).grid(row=4, column=0, padx=14, pady=(4, 0), sticky="w")
        ctk.CTkButton(maestro, text="📍", width=36, command=self._alternar_ubicacion
                      ).grid(row=4, column=1, padx=(0, 14), pady=(4, 0))
        self.lbl_trabajo = ctk.CTkLabel(maestro, text="", font=ctk.CTkFont(size=11),
                                        text_color="gray", anchor="w", justify="left",
                                        wraplength=400)
        self.lbl_trabajo.grid(row=5, column=0, columnspan=2, padx=14, pady=(0, 8), sticky="w")

        # Ubicación: el botón 📍 muestra u oculta este panel
        self.panel_ubicacion = ctk.CTkFrame(maestro, fg_color="transparent")
        self.panel_ubicacion.grid_columnconfigure(0, weight=1)
        self.entrada_ubicacion = ctk.CTkEntry(self.panel_ubicacion)
        self.entrada_ubicacion.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.entrada_ubicacion.bind("<Return>", lambda e: self._guardar_ubicacion())
        self.entrada_ubicacion.bind("<Escape>", lambda e: self._alternar_ubicacion())
        ctk.CTkButton(self.panel_ubicacion, text="Guardar", width=80,
                      command=self._guardar_ubicacion).grid(row=0, column=1)
        self.lbl_ubicacion = ctk.CTkLabel(self.panel_ubicacion, text="", font=ctk.CTkFont(size=11),
                                          anchor="w", justify="left", wraplength=400)
        self.lbl_ubicacion.grid(row=1, column=0, columnspan=2, sticky="w")

        # Sombras (juegos oscuros)
        self._crear_panel_sombras(row=2)

        # Lista de monitores
        self.lista = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.lista.grid(row=3, column=0, sticky="nsew", padx=10, pady=4)
        self.lista.grid_columnconfigure(0, weight=1)

        self.lbl_pie = ctk.CTkLabel(self, text="Detectando monitores…",
                                    font=ctk.CTkFont(size=11), text_color="gray")
        self.lbl_pie.grid(row=4, column=0, sticky="w", padx=18, pady=(0, 10))

        self.protocol("WM_DELETE_WINDOW", self._ocultar_a_bandeja)
        self.bind("<Up>", lambda e: self._ajustar_maestro(+5))
        self.bind("<Down>", lambda e: self._ajustar_maestro(-5))
        self._iniciar_bandeja()
        self.detectar()
        self._iniciar_sombras()
        self.after(INTERVALO_TRABAJO_MS, self._bucle_trabajo)

    # ----- sombras
    def _crear_panel_sombras(self, row: int):
        panel = ctk.CTkFrame(self, corner_radius=12)
        panel.grid(row=row, column=0, sticky="ew", padx=16, pady=6)
        panel.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(panel, text="🌗  Negros (juegos oscuros)",
                     font=ctk.CTkFont(size=14, weight="bold"), anchor="w"
                     ).grid(row=0, column=0, sticky="w", padx=14, pady=(10, 0))
        self.lbl_sombras = ctk.CTkLabel(panel, text="Off", width=48,
                                        font=ctk.CTkFont(size=18, weight="bold"))
        self.lbl_sombras.grid(row=0, column=1, rowspan=2, padx=(0, 14))
        self.slider_sombras = ctk.CTkSlider(panel, from_=-100, to=100, number_of_steps=200,
                                            command=self._sombras_movido)
        self.slider_sombras.grid(row=1, column=0, sticky="ew", padx=14, pady=(6, 8))

        botones = ctk.CTkFrame(panel, fg_color="transparent")
        botones.grid(row=2, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 6))
        for i, (nombre, valor) in enumerate(SOMBRAS_PRESETS.items()):
            botones.grid_columnconfigure(i, weight=1)
            ctk.CTkButton(botones, text=nombre, height=32,
                          fg_color=("gray80", "gray25"), text_color=("black", "white"),
                          hover_color=("gray70", "gray35"),
                          command=lambda v=valor: self.set_sombras(v)
                          ).grid(row=0, column=i, sticky="ew", padx=4)
        self.lbl_sombras_info = ctk.CTkLabel(
            panel, text=self._texto_sombras(),
            font=ctk.CTkFont(size=11), text_color="gray", anchor="w",
            justify="left", wraplength=400)
        self.lbl_sombras_info.grid(row=3, column=0, columnspan=2, sticky="w",
                                   padx=14, pady=(0, 4))

        juego = ctk.CTkFrame(panel, fg_color="transparent")
        juego.grid(row=4, column=0, columnspan=2, sticky="ew", padx=14, pady=(0, 10))
        juego.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(juego, text=f"Brillo con {HOTKEY_SOMBRAS}:",
                     font=ctk.CTkFont(size=12)).grid(row=0, column=0, sticky="w")
        self.slider_brillo_juego = ctk.CTkSlider(juego, from_=0, to=100, number_of_steps=100,
                                                 command=self._brillo_juego_movido)
        self.slider_brillo_juego.grid(row=0, column=1, sticky="ew", padx=8)
        self.lbl_brillo_juego = ctk.CTkLabel(juego, text="", width=40,
                                             font=ctk.CTkFont(size=12, weight="bold"))
        self.lbl_brillo_juego.grid(row=0, column=2)
        bj = int(self.cfg.get("brillo_juego", BRILLO_JUEGO_DEFAULT))
        self.slider_brillo_juego.set(bj)
        self.lbl_brillo_juego.configure(text=f"{bj}%")
        if not self.sombras:
            self.slider_sombras.configure(state="disabled")
            self.lbl_sombras_info.configure(text="No disponible en este equipo.",
                                            text_color="#e07a5f")

    @staticmethod
    def _etiqueta_sombras(valor: int) -> str:
        return "Off" if valor == 0 else f"{valor:+d}"

    @staticmethod
    def _texto_sombras(fallidos: list[str] | None = None) -> str:
        texto = ("← Negros más profundos · → más detalle en sombras.\n"
                 f"{HOTKEY_SOMBRAS}: modo juego oscuro (negros + brillo bajo; otra vez = "
                 "volver).  Ctrl+Alt+↑/↓: brillo  ·  Ctrl+Alt+←/→: negros.")
        if fallidos:
            texto += f"\nNo disponibles (los usa otra app): {', '.join(fallidos)}"
        return texto

    def _iniciar_sombras(self):
        if not self.sombras:
            return
        # Siempre arranca apagado: la curva aclara los fondos oscuros del IDE/terminal,
        # así que solo se enciende a mano (botón o atajo) para jugar.
        self.set_sombras(0)
        VK_LEFT, VK_UP, VK_RIGHT, VK_DOWN = 0x25, 0x26, 0x27, 0x28
        fallidos = registrar_atajos([
            (HOTKEY_SOMBRAS, ord("S"), False, lambda: self.after(0, self.alternar_sombras)),
            ("Ctrl+Alt+↑", VK_UP, True,
             lambda: self.after(0, lambda: self.atajo_brillo(+PASO_BRILLO_ATAJO))),
            ("Ctrl+Alt+↓", VK_DOWN, True,
             lambda: self.after(0, lambda: self.atajo_brillo(-PASO_BRILLO_ATAJO))),
            ("Ctrl+Alt+←", VK_LEFT, True,
             lambda: self.after(0, lambda: self.atajo_negros(-PASO_NEGROS_ATAJO))),
            ("Ctrl+Alt+→", VK_RIGHT, True,
             lambda: self.after(0, lambda: self.atajo_negros(+PASO_NEGROS_ATAJO))),
        ])
        if fallidos:
            self.lbl_sombras_info.configure(text=self._texto_sombras(fallidos))
        self._vigilar_sombras()

    def _vigilar_sombras(self):
        """Cada 3 s vuelve a poner la curva si Windows/el driver/un juego la resetea."""
        if self.sombras and self.sombras.nivel != 0:
            threading.Thread(target=self.sombras.mantener, daemon=True).start()
        self.after(3000, self._vigilar_sombras)

    def _sombras_movido(self, valor):
        valor = int(valor)
        self.lbl_sombras.configure(text=self._etiqueta_sombras(valor))
        if self._job_sombras:
            self.after_cancel(self._job_sombras)
        self._job_sombras = self.after(60, lambda: self.set_sombras(valor, mover=False))

    def set_sombras(self, valor: int, mover: bool = True):
        if not self.sombras:
            return
        valor = max(-100, min(100, int(valor)))
        if mover:
            self.slider_sombras.set(valor)
            self.lbl_sombras.configure(text=self._etiqueta_sombras(valor))
        ok = self.sombras.aplicar(valor)
        if not ok:
            self.lbl_sombras_info.configure(
                text="Windows rechazó la curva (¿HDR activado?).", text_color="#e07a5f")
        self.cfg["sombras"] = valor
        if valor != 0:
            self.cfg["negros_ultimo"] = valor
        guardar_config(self.cfg)

    def _brillo_juego_movido(self, valor):
        valor = int(valor)
        self.lbl_brillo_juego.configure(text=f"{valor}%")
        self.cfg["brillo_juego"] = valor
        guardar_config(self.cfg)
        if self._brillo_guardado is not None:      # modo juego activo: se ve al momento
            for f in self.filas:
                if f.pantalla.ok:
                    f.set_valor(valor)
            self._sincronizar_maestro()

    @staticmethod
    def _clave(i: int, fila: "FilaMonitor") -> str:
        return f"{i}:{fila.pantalla.nombre}"

    def alternar_sombras(self):
        """Ctrl+Alt+S y bandeja: entra/sale del modo juego oscuro."""
        if not self.sombras:
            return
        if self._brillo_guardado is not None:
            self._salir_modo_juego()
        elif self.sombras.nivel != 0:
            self.set_sombras(0)      # negros puestos a mano con los botones: solo se quitan
        else:
            self._entrar_modo_juego()

    def _entrar_modo_juego(self):
        brillo = int(self.cfg.get("brillo_juego", BRILLO_JUEGO_DEFAULT))
        self._brillo_guardado = {}
        for i, f in enumerate(self.filas):
            if f.pantalla.ok:
                self._brillo_guardado[self._clave(i, f)] = int(f.slider.get())
                f.set_valor(brillo)
        self._sincronizar_maestro()
        negros = (int(self.cfg.get("negros_ultimo", SOMBRAS_ULTIMO_DEFAULT))
                  or SOMBRAS_ULTIMO_DEFAULT)
        self.set_sombras(negros)
        self.lbl_pie.configure(
            text=f"Modo juego oscuro: brillo {brillo}% · negros {negros:+d}  "
                 f"({HOTKEY_SOMBRAS} para volver)")

    def atajo_brillo(self, delta: int):
        """Ctrl+Alt+↑/↓: sube/baja todos los monitores. En modo juego se recuerda."""
        if not any(f.pantalla.ok for f in self.filas):
            return
        self._ajustar_maestro(delta)
        nuevo = int(self.slider_maestro.get())
        if self._brillo_guardado is not None:
            self.cfg["brillo_juego"] = nuevo
            self.slider_brillo_juego.set(nuevo)
            self.lbl_brillo_juego.configure(text=f"{nuevo}%")
            guardar_config(self.cfg)
        self.lbl_pie.configure(text=f"Brillo {nuevo}%")

    def atajo_negros(self, delta: int):
        """Ctrl+Alt+←/→: negros más profundos / más detalle en sombras."""
        if not self.sombras:
            return
        nuevo = max(-100, min(100, self.sombras.nivel + delta))
        self.set_sombras(nuevo)
        self.lbl_pie.configure(text=f"Negros {self._etiqueta_sombras(nuevo)}")

    def _salir_modo_juego(self):
        guardado, self._brillo_guardado = self._brillo_guardado or {}, None
        for i, f in enumerate(self.filas):
            v = guardado.get(self._clave(i, f))
            if v is not None and f.pantalla.ok:
                f.set_valor(v)
        self._sincronizar_maestro()
        self.set_sombras(0)
        self.lbl_pie.configure(text="Modo juego oscuro desactivado: brillo restaurado")
        self._aplicar_trabajo()

    # ----- modo trabajo automático
    def _trabajo_activo(self) -> bool:
        return bool(self.cfg.get("trabajo_auto")) and self._brillo_guardado is None

    def _switch_trabajo(self):
        self._set_trabajo_auto(bool(self.var_trabajo.get()))

    def _set_trabajo_auto(self, activo: bool):
        self.cfg["trabajo_auto"] = activo
        self.var_trabajo.set(activo)
        guardar_config(self.cfg)
        if activo:
            self._aplicar_trabajo()
        else:
            self.lbl_trabajo.configure(text="Brillo fijo (modo trabajo automático apagado)")

    def _alternar_ubicacion(self):
        if self.panel_ubicacion.winfo_manager():
            self.panel_ubicacion.grid_forget()
            return
        t = self.cfg["trabajo"]
        self.entrada_ubicacion.delete(0, "end")
        self.entrada_ubicacion.insert(0, f"{t['lat']}, {t['lon']}")
        self.lbl_ubicacion.configure(
            text="Latitud, longitud (en Google Maps, clic derecho en el mapa para\n"
                 "copiarlas). Solo se guardan en este equipo.", text_color="gray")
        self.panel_ubicacion.grid(row=6, column=0, columnspan=2, sticky="ew", padx=14, pady=(0, 8))
        self.entrada_ubicacion.focus()
        self.entrada_ubicacion.select_range(0, "end")

    def _guardar_ubicacion(self):
        coordenadas = leer_coordenadas(self.entrada_ubicacion.get())
        if not coordenadas:
            self.lbl_ubicacion.configure(text="No es válido. Escríbelo así: 40.4168, -3.7038",
                                         text_color="#e07a5f")
            return
        self.cfg["trabajo"]["lat"], self.cfg["trabajo"]["lon"] = coordenadas
        guardar_config(self.cfg)
        self._alternar_ubicacion()
        self.lbl_pie.configure(text="Ubicación guardada")
        self._aplicar_trabajo()

    def _guardar_luego(self):
        if self._job_guardar:
            self.after_cancel(self._job_guardar)
        self._job_guardar = self.after(800, lambda: guardar_config(self.cfg))

    def _monitor_movido_a_mano(self, fila: "FilaMonitor", valor: int):
        if self._trabajo_activo() and self._modelo_trabajo is not None:
            base = self._modelo_trabajo + int(self.cfg.get("trabajo_ajuste", 0))
            self.cfg["trabajo_ajuste_monitor"][fila.pantalla.nombre] = valor - base
            self._guardar_luego()

    def _objetivo_trabajo(self, fila: "FilaMonitor") -> int:
        v = (self._modelo_trabajo + int(self.cfg.get("trabajo_ajuste", 0))
             + int(self.cfg["trabajo_ajuste_monitor"].get(fila.pantalla.nombre, 0)))
        return max(5, min(100, v))

    def _mostrar_info_trabajo(self, texto: str | None = None):
        if texto is not None:
            self._texto_trabajo = texto
        aj = int(self.cfg.get("trabajo_ajuste", 0))
        extra = f" · tu ajuste {aj:+d}" if aj else ""
        self.lbl_trabajo.configure(
            text=f"{getattr(self, '_texto_trabajo', '')} → {self._modelo_trabajo}%{extra}"
                 "  (si corriges el brillo a mano, se recuerda)")

    def _aplicar_trabajo(self):
        """Calcula el brillo según el sol y lo pone en los monitores (si toca)."""
        try:
            valor, texto = brillo_trabajo(self.cfg["trabajo"])
        except Exception as e:
            self.lbl_trabajo.configure(text=f"No se pudo calcular el sol: {e}")
            return
        self._modelo_trabajo = valor
        if not self.cfg.get("trabajo_auto"):
            self.lbl_trabajo.configure(text="Brillo fijo (modo trabajo automático apagado)")
            return
        if self._brillo_guardado is not None:
            self.lbl_trabajo.configure(text="En pausa mientras está el modo juego oscuro")
            return
        for f in self.filas:
            if f.pantalla.ok:
                objetivo = self._objetivo_trabajo(f)
                if abs(int(f.slider.get()) - objetivo) >= 1:
                    f.set_valor(objetivo)
        self._sincronizar_maestro()
        self._mostrar_info_trabajo(texto)

    def _bucle_trabajo(self):
        self._aplicar_trabajo()
        self.after(INTERVALO_TRABAJO_MS, self._bucle_trabajo)

    # ----- detección
    def detectar(self):
        self.btn_refrescar.configure(state="disabled")
        self.lbl_pie.configure(text="Detectando monitores…")
        for f in self.filas:
            f.destroy()
        self.filas = []

        def trabajo():
            try:
                pantallas = detectar_pantallas()
            except Exception as e:
                err = f"Error al detectar monitores: {e}"
                self.after(0, lambda: (self.lbl_pie.configure(text=err, text_color="#e07a5f"),
                                       self.btn_refrescar.configure(state="normal")))
                return
            self.after(0, lambda: self._mostrar(pantallas))
        threading.Thread(target=trabajo, daemon=True).start()

    def _mostrar(self, pantallas):
        self.pantallas = pantallas
        for i, p in enumerate(pantallas):
            fila = FilaMonitor(self.lista, p, on_change=self._sincronizar_maestro,
                               on_usuario=self._monitor_movido_a_mano)
            fila.grid(row=i, column=0, sticky="ew", pady=5, padx=4)
            self.filas.append(fila)
        activos = [p for p in pantallas if p.ok]
        if not pantallas:
            self.lbl_pie.configure(text="No se encontró ningún monitor compatible.")
        else:
            self.lbl_pie.configure(
                text=f"{len(activos)} de {len(pantallas)} monitores responden  ·  ↑/↓ ajustan todos")
        self._sincronizar_maestro()
        self.btn_refrescar.configure(state="normal")
        self._aplicar_trabajo()

    # ----- maestro
    def _sincronizar_maestro(self):
        activos = [f for f in self.filas if f.pantalla.ok]
        if not activos:
            self.lbl_maestro.configure(text="—")
            self.slider_maestro.configure(state="disabled")
            return
        self.slider_maestro.configure(state="normal")
        media = round(sum(f.slider.get() for f in activos) / len(activos))
        self._sincronizando = True
        self.slider_maestro.set(media)
        self._sincronizando = False
        self.lbl_maestro.configure(text=f"{media}%")

    def _maestro_movido(self, valor):
        if self._sincronizando:
            return
        valor = int(valor)
        self.lbl_maestro.configure(text=f"{valor}%")
        for f in self.filas:
            f.set_valor(valor)
        if self._trabajo_activo() and self._modelo_trabajo is not None:
            # Corrección a mano (deslizador, ↑/↓, Ctrl+Alt+↑/↓): se recuerda y se sigue
            # sumando al cálculo del sol (p. ej. si está nublado o con la persiana bajada).
            self.cfg["trabajo_ajuste"] = valor - self._modelo_trabajo
            self.cfg["trabajo_ajuste_monitor"] = {}
            self._guardar_luego()
            self._mostrar_info_trabajo()

    def aplicar_a_todos(self, valor: int):
        self._sincronizando = True
        self.slider_maestro.set(valor)
        self._sincronizando = False
        self._maestro_movido(valor)

    def _ajustar_maestro(self, delta: int):
        actual = int(self.slider_maestro.get())
        self.aplicar_a_todos(max(0, min(100, actual + delta)))

    def _pulsar_preset(self, nombre: str, valor: int):
        if nombre == "Trabajo":
            self._set_trabajo_auto(True)
            return
        self._set_trabajo_auto(False)      # Noche/Día son valores fijos
        self.aplicar_a_todos(valor)

    def _guardar_preset(self, nombre: str):
        valor = int(self.slider_maestro.get())
        self.cfg["presets"][nombre] = valor
        guardar_config(self.cfg)
        for n, b in self.botones_preset:
            if n == nombre:
                b.configure(text=f"{nombre}\n{valor}%",
                            command=lambda n=nombre, v=valor: self._pulsar_preset(n, v))
        self.lbl_pie.configure(text=f"Preset «{nombre}» guardado en {valor}%")

    def _toggle_tema(self):
        nuevo = "light" if ctk.get_appearance_mode().lower() == "dark" else "dark"
        ctk.set_appearance_mode(nuevo)
        self.btn_tema.configure(text="🌙" if nuevo == "dark" else "☀")
        self.cfg["tema"] = nuevo
        guardar_config(self.cfg)

    # ----- bandeja del sistema
    def _iniciar_bandeja(self):
        try:
            import pystray
            from PIL import Image, ImageDraw
        except ImportError:
            return
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((16, 16, 48, 48), fill=(255, 200, 60, 255))
        for ang in range(0, 360, 45):
            r = math.radians(ang)
            d.line((32 + 22 * math.cos(r), 32 + 22 * math.sin(r),
                    32 + 30 * math.cos(r), 32 + 30 * math.sin(r)),
                   fill=(255, 200, 60, 255), width=5)

        def mostrar(icon=None, item=None):
            self.after(0, self._mostrar_ventana)

        def salir(icon=None, item=None):
            self.after(0, self._salir)

        def accion_preset(n, v):
            def _accion(icon, item):
                self.after(0, lambda: self._pulsar_preset(n, v))
            return _accion

        items = [pystray.MenuItem("Abrir", mostrar, default=True)]
        for nombre, valor in self.cfg["presets"].items():
            etiqueta = "Trabajo (auto ☀)" if nombre == "Trabajo" else f"{nombre} ({valor}%)"
            items.append(pystray.MenuItem(etiqueta, accion_preset(nombre, valor)))

        def alternar_inicio(icon, item):
            set_inicio_con_windows(not inicio_con_windows())

        def alternar_sombras(icon, item):
            self.after(0, self.alternar_sombras)

        items.append(pystray.Menu.SEPARATOR)
        items.append(pystray.MenuItem(
            f"Modo juego oscuro ({HOTKEY_SOMBRAS})", alternar_sombras,
            checked=lambda item: self._brillo_guardado is not None
            or bool(self.sombras and self.sombras.nivel != 0)))
        def alternar_trabajo(icon, item):
            self.after(0, lambda: self._set_trabajo_auto(not self.cfg.get("trabajo_auto")))

        items.append(pystray.MenuItem("Modo trabajo automático", alternar_trabajo,
                                      checked=lambda item: bool(self.cfg.get("trabajo_auto"))))
        items.append(pystray.MenuItem("Iniciar con Windows", alternar_inicio,
                                      checked=lambda item: inicio_con_windows()))
        items.append(pystray.MenuItem("Salir", salir))
        self._tray = pystray.Icon(APP_NAME, img, APP_NAME, pystray.Menu(*items))
        threading.Thread(target=self._tray.run, daemon=True).start()

    def _mostrar_ventana(self):
        self.deiconify()
        self.lift()
        self.focus_force()

    def _ocultar_a_bandeja(self):
        if self._tray:
            self.withdraw()
        else:
            self._salir()

    def _salir(self):
        if self._brillo_guardado:          # deja los monitores con su brillo normal
            for i, f in enumerate(self.filas):
                v = self._brillo_guardado.get(self._clave(i, f))
                if v is not None:
                    f.pantalla.escribir(v)
            self._brillo_guardado = None
        if self.sombras and self.sombras.nivel != 0:
            try:
                self.sombras.restaurar()   # deja la pantalla como estaba
            except Exception:
                pass
        if self._tray:
            try:
                self._tray.stop()
            except Exception:
                pass
        self.destroy()
        sys.exit(0)


if __name__ == "__main__":
    evento = instancia_unica()
    if evento is None:
        sys.exit(0)
    app = App()
    # El hilo arranca con el mainloop ya en marcha: antes, app.after fallaría desde otro hilo.
    app.after(0, lambda: threading.Thread(
        target=esperar_avisos, args=(evento, lambda: app.after(0, app._mostrar_ventana)),
        daemon=True).start())
    app.mainloop()
