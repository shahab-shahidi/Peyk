; Inno Setup Script for Peyk 1.0.31 Windows Installer (Peyk-Setup-1.0.31.exe)
#define MyAppName "Peyk"
#define MyAppVersion "1.0.31"
#define MyAppPublisher "Shahab Shahidi"
#define MyAppURL "https://github.com/shahab-shahidi/Peyk"
#define MyAppExeName "Peyk.exe"

[Setup]
AppId={{7A9C8E4B-5D2F-4E81-9F6A-3B1E4C9D2026}}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
LicenseFile=..\..\LICENSE
OutputDir=..\..\dist-win
OutputBaseFilename=Peyk-Setup-1.0.31
SetupIconFile=..\..\static\peyk.ico
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "autostart"; Description: "Start Peyk background sync when Windows starts"; GroupDescription: "Startup"

[Files]
Source: "..\..\dist\Peyk\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
Name: "{userstartup}\Peyk Background Sync"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--daemon"; Tasks: autostart

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
