; Instalador de Control de Brillo. Lo compila compilar.bat, que le pasa la versión.
#define Nombre "Control de Brillo"
#define Exe Nombre + ".exe"

[Setup]
AppId=ControlBrillo.App
AppName={#Nombre}
AppVersion={#Version}
AppPublisher=nbch0203
AppPublisherURL=https://github.com/nbch0203/Monitor-Brightness
; Pide cerrar la app antes de actualizar o desinstalar (mutex creado en brillo.py)
AppMutex=ControlBrillo.App
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
; Carpeta distinta de la de instalar.py, para que desinstalar.bat no borre esta
DefaultDirName={autopf}\ControlBrillo
DisableProgramGroupPage=yes
SetupIconFile=icono.ico
UninstallDisplayIcon={app}\{#Exe}
OutputDir=dist
OutputBaseFilename=ControlDeBrillo-Instalador
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "escritorio"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
; Sustituye a la instalación hecha con instalar.bat
Type: files; Name: "{localappdata}\Programs\{#Nombre}\brillo.py"
Type: files; Name: "{localappdata}\Programs\{#Nombre}\icono.ico"
Type: dirifempty; Name: "{localappdata}\Programs\{#Nombre}"

[Files]
Source: "dist\{#Nombre}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{autoprograms}\{#Nombre}"; Filename: "{app}\{#Exe}"; AppUserModelID: "ControlBrillo.App"
Name: "{autodesktop}\{#Nombre}"; Filename: "{app}\{#Exe}"; AppUserModelID: "ControlBrillo.App"; Tasks: escritorio
; Si ya existían (inicio con Windows, anclado a la barra), que apunten a esta versión
Name: "{userstartup}\{#Nombre}"; Filename: "{app}\{#Exe}"; Check: Existe('{userstartup}\{#Nombre}.lnk')
Name: "{userappdata}\Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar\{#Nombre}"; Filename: "{app}\{#Exe}"; AppUserModelID: "ControlBrillo.App"; Check: Existe('{userappdata}\Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar\{#Nombre}.lnk')

[Run]
Filename: "{app}\{#Exe}"; Description: "{cm:LaunchProgram,{#Nombre}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Lo crea la app al activar «Iniciar con Windows»
Type: files; Name: "{userstartup}\{#Nombre}.lnk"

[Code]
function Existe(Ruta: String): Boolean;
begin
  Result := FileExists(ExpandConstant(Ruta));
end;
