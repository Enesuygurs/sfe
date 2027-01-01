; SFE kurulum dosyası (Inno Setup 6). tools/paketle.py --kurulum tarafından derlenir.
; Yönetici izni istemez; ayarlar %APPDATA%\SFE içinde kalır ve kaldırırken silinmez.
#ifndef Surum
  #error Surum verilmedi: iscc /DSurum=2.1.0 /DKaynak=...\SFE /DCikti=... /DSimge=...
#endif

[Setup]
AppId={{8E1B6C0A-4F0E-4B7E-9C5D-5F2A7B1D3E90}
AppName=Subtitles for Everyone
AppVersion={#Surum}
AppPublisherURL=https://github.com/Enesuygurs/sfe
AppPublisher=Enesuygurs
DefaultDirName={autopf}\SFE
DefaultGroupName=Subtitles for Everyone
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
AppMutex=SFE_SubtitlesForEveryone
OutputDir={#Cikti}
OutputBaseFilename=SFE-{#Surum}-kurulum
SetupIconFile={#Simge}
UninstallDisplayIcon={app}\SFE.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "tr"; MessagesFile: "compiler:Languages\Turkish.isl"
Name: "de"; MessagesFile: "compiler:Languages\German.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "it"; MessagesFile: "compiler:Languages\Italian.isl"
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "ja"; MessagesFile: "compiler:Languages\Japanese.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
; 2.2.0 ve öncesinin Başlat menüsü kısayolu "SFE" adındaydı
Type: files; Name: "{autoprograms}\SFE.lnk"

[Files]
Source: "{#Kaynak}\*"; DestDir: "{app}"; Excludes: "config.ini,*.log"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Subtitles for Everyone"; Filename: "{app}\SFE.exe"
Name: "{autodesktop}\Subtitles for Everyone"; Filename: "{app}\SFE.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "SFE"; Flags: uninsdeletevalue dontcreatekey

[Run]
Filename: "{app}\SFE.exe"; Description: "{cm:LaunchProgram,Subtitles for Everyone}"; Flags: nowait postinstall skipifsilent
