[Setup]
AppId={{8F64B5D2-4A79-4E3A-B102-3D7C5F9E8A10}
AppName=ZENSTRO Voice Studio
AppVersion=1.0.0
AppPublisher=ZENSTRO
AppPublisherURL=https://zenstro.in
DefaultDirName={localappdata}\Programs\ZenstroVoiceStudio
DefaultGroupName=ZENSTRO Voice Studio
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
SetupIconFile=assets\icon.ico
UninstallDisplayIcon={app}\ZENSTRO Voice Studio.exe
OutputDir=..\dist
OutputBaseFilename=ZENSTRO-Voice-Studio-Setup-1.0.0
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\win-unpacked\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\ZENSTRO Voice Studio"; Filename: "{app}\ZENSTRO Voice Studio.exe"; IconFilename: "{app}\resources\icon.ico"
Name: "{autodesktop}\ZENSTRO Voice Studio"; Filename: "{app}\ZENSTRO Voice Studio.exe"; IconFilename: "{app}\resources\icon.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\ZENSTRO Voice Studio.exe"; Description: "{cm:LaunchProgram,ZENSTRO Voice Studio}"; Flags: nowait postinstall skipifsilent
