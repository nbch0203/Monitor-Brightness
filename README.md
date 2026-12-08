# Control de Brillo

App de escritorio para Windows que ajusta el brillo de tus monitores sin tocar los botones físicos.

- **Monitores externos:** por **DDC/CI** (HDMI / DisplayPort / USB-C).
- **Pantalla de portátil:** por **WMI**.

## Instalación

1. Instala [Python](https://www.python.org/downloads/) si no lo tienes (marca "Add python.exe to PATH").
2. Doble clic en `instalar.bat`.
3. Abre **Control de Brillo** desde el menú Inicio o el escritorio.

Para quitarla, doble clic en `desinstalar.bat`.

### Por qué no un .exe

Windows 11 trae **Smart App Control**, que bloquea cualquier `.exe` sin una firma digital de confianza y no deja saltarse el aviso. Firmar requiere un certificado de pago. Por eso la app se instala en `%LOCALAPPDATA%\Programs\Control de Brillo` y sus accesos directos la abren con `pythonw.exe`, que está firmado por la Python Software Foundation y Windows sí permite.

`compilar.bat` sigue generando `dist\Control de Brillo.exe`, pero solo funcionará en equipos con Smart App Control desactivado.

## Funciones

- Un deslizador por monitor y un deslizador maestro para todos.
- Presets **Noche / Día** (valores fijos; clic derecho para guardar el brillo actual) y **Trabajo (auto ☀)**.
- **Modo trabajo automático:** cada minuto calcula la posición del sol para tu sitio y ajusta el brillo según si es de noche, de día con luz difusa, o si el sol entra por la ventana y da hacia la pantalla (lo que más lava la imagen). Se activa con el interruptor, con el preset **Trabajo** o desde la bandeja; **Noche/Día** lo apagan.
  - Sin sensor de luz no sabe si está nublado o si la persiana está bajada: si corriges el brillo a mano (deslizadores, ↑/↓ o Ctrl+Alt+↑/↓), esa corrección se recuerda y se sigue sumando al cálculo. Si mueves solo un monitor, se recuerda para ese monitor.
  - Se pone en pausa con el modo juego oscuro y vuelve al salir de él.
  - Sitio, orientación y brillos base en `config.json` → `"trabajo"`: `lat`, `lon`, `ventana_azimut` (hacia dónde da la ventana), `mirada_azimut` (hacia dónde miras al mirar el monitor), `noche`, `dia`, `sol`.
- Flechas ↑ / ↓ suben o bajan todos los monitores de 5 en 5.
- Al cerrar la ventana la app se queda en la bandeja del sistema. Desde el icono puedes abrirla, aplicar presets, activar **Iniciar con Windows** o salir.
- Botón ⟳ para volver a detectar monitores (por ejemplo tras conectar uno).
- **Negros (juegos oscuros):** cambia la curva de los tonos oscuros con la tabla gamma de la GPU, sin tocar el negro ni el blanco puros. Deslizador de −100 a +100 y presets **Negro profundo / Off / Ver sombras**.
  - **Hacia la izquierda (Negro profundo):** los grises casi negros bajan a negro. En un IPS es lo que hace que las zonas oscuras de un juego se vean negras y no grises (por ejemplo, con −50 el gris 26 pasa a 10).
  - **Hacia la derecha (Ver sombras):** los grises casi negros suben, para distinguir cosas en zonas muy oscuras.
  - **Ctrl+Alt+S = modo juego oscuro** (también dentro del juego, o desde el menú de la bandeja): pone el último ajuste de negros y baja todos los monitores al brillo elegido en "Brillo con Ctrl+Alt+S" (20% por defecto). Pulsándolo otra vez vuelve cada monitor a su brillo anterior y quita la curva. Si cierras la app en modo juego, también restaura el brillo.
  - **Ctrl+Alt+↑ / ↓** suben/bajan el brillo de todos los monitores de 5 en 5 (en modo juego, el nuevo valor se guarda como brillo de juego).
  - **Ctrl+Alt+← / →** negros más profundos / más detalle en sombras, de 5 en 5 (se guarda para la próxima vez).
  - Todos los atajos funcionan dentro de los juegos; si mantienes pulsadas las flechas, el cambio se repite.
  - Arranca siempre apagado (para trabajar no conviene tocar los fondos oscuros del editor) y se quita al salir de la app.
  - Se vuelve a aplicar solo cada 3 s si Windows, el driver o un juego lo resetean. No funciona con HDR activado, ni en juegos en pantalla completa exclusiva que fuerzan su propia gamma (usa ventana sin bordes).

## Si un monitor aparece como "No responde"

1. **HDR activado.** Con HDR encendido en Windows, muchos monitores bloquean el brillo y algunos cierran DDC/CI por completo. Pulsa `Win + Alt + B` para desactivar HDR y luego el botón ⟳ de la app. En modo HDR el brillo se ajusta desde Configuración → Sistema → Pantalla → HDR → "Brillo del contenido SDR".

2. **DDC/CI desactivado en el monitor.** Entra en el menú del propio monitor (OSD) y activa la opción **DDC/CI** (suele estar en "Sistema", "Otros" o "Configuración").

3. **Cable o adaptador.** Algunos cables o adaptadores HDMI baratos no pasan la señal DDC/CI.

## Arranque automático con Windows

Clic derecho en el icono de la bandeja y marca **Iniciar con Windows**.

## Configuración

Los presets y el tema se guardan en `%APPDATA%\ControlBrillo\config.json`.