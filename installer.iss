; Installer fuer Deep Work (Inno Setup 6, ohne Adminrechte). Wird von build.bat aufgerufen.
#define AppExe "DeepWork.exe"
#define AppVersion GetStringFileInfo("build\dist\DeepWork\" + AppExe, "ProductVersion")

[Setup]
AppId={{8E0B7C52-4C1D-4E0B-9B53-2D6A1F7C9E41}
AppName=Deep Work
AppVersion={#AppVersion}
AppVerName=Deep Work {#AppVersion}
VersionInfoVersion={#AppVersion}
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\DeepWork
DisableDirPage=yes
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern dynamic
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName=Deep Work
OutputDir=dist
OutputBaseFilename=DeepWork-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
; Solange die App oder der Waechter einer strikten Sperre laeuft, wird weder installiert noch deinstalliert.
AppMutex=DeepWork.App,DeepWork.Watch
CloseApplications=no
; Windows das neue Symbol sofort anzeigen lassen
ChangesAssociations=yes

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[InstallDelete]
; Bibliotheken der Vorversion; eine alte config.json im Programmordner bleibt liegen
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "build\dist\DeepWork\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{userprograms}\Deep Work"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; AppUserModelID: "DeepWork.App"; Comment: "Programme und Webseiten für eine festgelegte Zeit sperren"
Name: "{userdesktop}\Deep Work"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; AppUserModelID: "DeepWork.App"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,Deep Work}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; nur der Zwischenspeicher der Oberflaeche - die Einstellungen in %APPDATA%\DeepWork bleiben erhalten
Type: filesandordirs; Name: "{localappdata}\DeepWork\webview"
Type: filesandordirs; Name: "{localappdata}\DeepWork\logos"

[Code]
// Version 1 kennzeichnete sich mit einem aus dem Programmordner abgeleiteten Namen.
function InitializeSetup(): Boolean;
var
  Suffix: String;
begin
  Suffix := Copy(GetMD5OfString(AnsiString(Lowercase(ExpandConstant('{localappdata}\Programs\DeepWork')))), 1, 10);
  Result := not CheckForMutexes('DeepWork.App.' + Suffix + ',DeepWork.Watch.' + Suffix);
  if not Result then
    SuppressibleMsgBox('Deep Work läuft noch. Bitte beende die App (bzw. warte das Ende der Sperre ab) und starte die Installation dann erneut.',
      mbError, MB_OK, IDOK);
end;
