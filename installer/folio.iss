; Inno Setup script for Folio.  Build with:  .\build.ps1 -Installer
;
; Folio runs on the bundled, signed pythonw.exe (Python Software Foundation) rather than a
; home-built .exe, so Windows Smart App Control lets it run.
#define AppName "Folio"
#ifndef AppVersion
  #define AppVersion "0.0.0"  ; normally passed in by build.ps1 from folio\__init__.py
#endif
#define AppUserModelID "Folio.PDF.1"
#define Launcher "{app}\runtime\pythonw.exe"
#define LaunchArgs '-E -s ""{app}\app\folio_main.py""'
#define AppIcon "{app}\app\folio.ico"

[Setup]
AppId={{5C3DBE2B-54D0-4916-9E3B-E7E136A9FC7A}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppName}
AppPublisherURL=https://github.com/SlamHammerfist/Folio
AppUpdatesURL=https://github.com/SlamHammerfist/Folio/releases
LicenseFile=..\LICENSE
VersionInfoVersion={#AppVersion}
VersionInfoDescription={#AppName} PDF reader and editor
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; Per-user install by default (no admin needed); the user may choose "all users".
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=Folio-Setup-{#AppVersion}
SetupIconFile=..\folio.ico
UninstallDisplayIcon={#AppIcon}
UninstallDisplayName={#AppName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
ChangesAssociations=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "openwith"; Description: "Add Folio to the ""Open with"" menu for PDF files"; GroupDescription: "File types:"

[InstallDelete]
; files from 1.0/1.1, which used a PyInstaller Folio.exe that Smart App Control blocks
Type: files; Name: "{app}\Folio.exe"
Type: filesandordirs; Name: "{app}\_internal"

[UninstallDelete]
; in-place updates may add files the installer never logged; remove the whole app folder
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\app.new"
Type: filesandordirs; Name: "{app}\app.old"

[Files]
Source: "..\dist\FolioApp\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{#Launcher}"; Parameters: "{#LaunchArgs}"; WorkingDir: "{app}\app"; IconFilename: "{#AppIcon}"; AppUserModelID: "{#AppUserModelID}"; Comment: "Read, edit and prepare PDFs"
Name: "{autodesktop}\{#AppName}"; Filename: "{#Launcher}"; Parameters: "{#LaunchArgs}"; WorkingDir: "{app}\app"; IconFilename: "{#AppIcon}"; AppUserModelID: "{#AppUserModelID}"; Tasks: desktopicon

[Registry]
; clean up keys written by 1.0/1.1 for the old Folio.exe
Root: HKA; Subkey: "Software\Classes\Applications\Folio.exe"; Flags: deletekey dontcreatekey
Root: HKA; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\Folio.exe"; Flags: deletekey dontcreatekey
; ProgID used for "Open with" (Windows lets the user pick the default themselves).
Root: HKA; Subkey: "Software\Classes\Folio.PDF"; ValueType: string; ValueName: ""; ValueData: "PDF Document"; Flags: uninsdeletekey; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\Folio.PDF"; ValueType: string; ValueName: "AppUserModelID"; ValueData: "{#AppUserModelID}"; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\Folio.PDF\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{#AppIcon}"; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\Folio.PDF\Application"; ValueType: string; ValueName: "ApplicationName"; ValueData: "{#AppName}"; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\Folio.PDF\Application"; ValueType: string; ValueName: "ApplicationIcon"; ValueData: "{#AppIcon}"; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\Folio.PDF\Application"; ValueType: string; ValueName: "AppUserModelID"; ValueData: "{#AppUserModelID}"; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\Folio.PDF\shell\open"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "{#AppName}"; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\Folio.PDF\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{#Launcher}"" {#LaunchArgs} ""%1"""; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "Folio.PDF"; ValueData: ""; Flags: uninsdeletevalue; Tasks: openwith

[Run]
Filename: "{#Launcher}"; Parameters: "{#LaunchArgs}"; WorkingDir: "{app}\app"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
; after an in-app (silent) update, start Folio again - as the user, not elevated
Filename: "{#Launcher}"; Parameters: "{#LaunchArgs}"; WorkingDir: "{app}\app"; Flags: nowait runasoriginaluser; Check: WizardSilent
