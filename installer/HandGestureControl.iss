; Inno Setup script - packages the PyInstaller output into a single Setup.exe
[Setup]
AppId={{6B1E4C6A-3F57-4B5B-9A52-5C0E2F1D7A11}
AppName=Hand Gesture Control
AppVersion=1.0.0
DefaultDirName={autopf}\Hand Gesture Control
DefaultGroupName=Hand Gesture Control
OutputDir=..\Output
OutputBaseFilename=HandGestureControl-Setup
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\HandGestureControl.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "..\dist\HandGestureControl\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Hand Gesture Control"; Filename: "{app}\HandGestureControl.exe"
Name: "{autodesktop}\Hand Gesture Control"; Filename: "{app}\HandGestureControl.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\HandGestureControl.exe"; Description: "Launch Hand Gesture Control"; Flags: nowait postinstall skipifsilent
