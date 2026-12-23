[Setup]
AppName=Prismora Launcher
AppVersion=1.0.13
AppPublisher=Prismora
DefaultDirName={autopf}\Prismora Launcher
DefaultGroupName=Prismora Launcher
OutputBaseFilename=PrismoraLauncher_Setup
OutputDir=Output
Compression=lzma2
SolidCompression=yes
SetupIconFile=prismora.ico
UninstallDisplayIcon={app}\PrismoraLauncher.exe
PrivilegesRequired=lowest
WizardStyle=modern

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Ярлыки:"

[Files]
Source: "dist\PrismoraLauncher.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Prismora Launcher"; Filename: "{app}\PrismoraLauncher.exe"
Name: "{autodesktop}\Prismora Launcher"; Filename: "{app}\PrismoraLauncher.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\PrismoraLauncher.exe"; Description: "Запустить Prismora Launcher"; Flags: nowait postinstall skipifsilent
