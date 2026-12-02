; PDF a DXF - convierte planos PDF vectoriales a DXF a escala real.
; Copyright (C) 2026 David Losada & IA
; SPDX-License-Identifier: AGPL-3.0-or-later
;
; Inno Setup 6: instalador de "PDF a DXF". Lo compila empaquetado\construir.ps1, que antes
; genera la carpeta de PyInstaller (_build\dist\PDF-a-DXF) y _build\datos_programa.iss (nombre,
; versión, autor y dirección, sacados de datos_programa.py).

#include "..\_build\datos_programa.iss"
#define Dist "..\_build\dist\" + MiNombreArchivo
; AppId de la versión 1.0.0 ("PDF a DWG"): se mantiene para que esta la sustituya
#define MiAppId "{00DD668D-E496-489C-A041-3B4284F81746}"

[Setup]
; AppId identifica la aplicación para actualizar/desinstalar: NO cambiarlo entre versiones
AppId={{#MiAppId}
AppName={#MiNombre}
AppVersion={#MiVersion}
AppVerName={#MiNombre} {#MiVersion}
; No hay empresa: como editor figura el mismo autor del aviso de copyright
AppPublisher={#MiAutor}
AppCopyright={#MiCopyright}
#if MiURL != ""
AppPublisherURL={#MiURL}
AppSupportURL={#MiURL}
AppUpdatesURL={#MiURL}/releases
#endif
; Por usuario sin pedir administrador ({autopf} = %LOCALAPPDATA%\Programs); el asistente deja
; elegir "para todos los usuarios" (entonces sí pide permisos y va a Archivos de programa)
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
DefaultDirName={autopf}\{#MiNombre}
DefaultGroupName={#MiNombre}
; la 1.0.0 se instalaba en "PDF a DWG": no reutilizar esa carpeta ni ese grupo
UsePreviousAppDir=no
UsePreviousGroup=no
DisableProgramGroupPage=yes
AllowNoIcons=yes
; La licencia se MUESTRA (página informativa, sin "Acepto"): la AGPL no exige aceptarla para usar
; el programa. El texto (aviso en español + LICENSE) lo genera empaquetado\preparar_datos.py.
InfoBeforeFile=..\_build\licencia_asistente.txt
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
Compression=lzma2/ultra64
SolidCompression=yes
LZMAUseSeparateProcess=yes
OutputDir=..\instalador
OutputBaseFilename={#MiNombreArchivo}-Setup-{#MiVersion}
SetupIconFile=..\pdf2dxf.ico
UninstallDisplayIcon={app}\{#MiExe}
UninstallDisplayName={#MiNombre}
WizardStyle=modern
VersionInfoVersion={#MiVersion}
VersionInfoProductName={#MiNombre}
VersionInfoProductVersion={#MiVersion}
VersionInfoDescription=Instalador de {#MiNombre}
VersionInfoCopyright={#MiCopyright}
CloseApplications=yes

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
; marcada por defecto
Name: "escritorio"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; restos de la versión 1.0.0 ("PDF a DWG"): accesos directos y ejecutable antiguos
Type: files; Name: "{autodesktop}\PDF a DWG.lnk"
Type: filesandordirs; Name: "{autoprograms}\PDF a DWG"
Type: files; Name: "{app}\PDF-A-DWG.exe"

[Files]
Source: "{#Dist}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; licencias junto al ejecutable
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENCIAS-DE-TERCEROS.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\licencias\*"; DestDir: "{app}\licencias"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MiNombre}"; Filename: "{app}\{#MiExe}"
Name: "{autodesktop}\{#MiNombre}"; Filename: "{app}\{#MiExe}"; Tasks: escritorio

[Run]
Filename: "{app}\{#MiExe}"; Description: "{cm:LaunchProgram,{#MiNombre}}"; Flags: nowait postinstall skipifsilent

; La configuración del usuario (%APPDATA%\PDF-a-DXF) no se toca al desinstalar.

[Code]
// Si la versión 1.0.0 ("PDF a DWG") estaba instalada en otra carpeta, se borra esa carpeta
// (solo si contiene su ejecutable PDF-A-DWG.exe), para que no quede un programa huérfano.
procedure CurStepChanged(CurStep: TSetupStep);
var
  Anterior, Nueva: String;
begin
  if CurStep = ssInstall then
  begin
    if RegQueryStringValue(HKA, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#MiAppId}_is1',
                           'Inno Setup: App Path', Anterior) then
    begin
      Anterior := RemoveBackslashUnlessRoot(Anterior);
      Nueva := RemoveBackslashUnlessRoot(ExpandConstant('{app}'));
      if (CompareText(Anterior, Nueva) <> 0) and FileExists(AddBackslash(Anterior) + 'PDF-A-DWG.exe') then
      begin
        Log('Quitando la instalación anterior de PDF a DWG en ' + Anterior);
        DelTree(Anterior, True, True, True);
      end;
    end;
  end;
end;
