#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{B7D2F5E8-6B4A-4C93-9E2E-8A1F3C6D4E10}
AppName=Latster Music Widget
AppVersion={#AppVersion}
AppPublisher=Latster
AppPublisherURL=https://github.com/Latster/latster-music-widget
AppSupportURL=https://github.com/Latster/latster-music-widget
DefaultDirName={localappdata}\Latster\MusicWidget
DefaultGroupName=Latster
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ChangesAssociations=yes
OutputDir=..\dist
OutputBaseFilename=Latster-Music-Widget-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
Uninstallable=yes
UninstallDisplayIcon={app}\latster-music-widget.exe
#if FileExists("..\build\latster_logo.ico")
SetupIconFile=..\build\latster_logo.ico
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\latster-music-widget\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Latster\Latster Music Widget"; Filename: "{app}\latster-music-widget.exe"; Parameters: "settings"
Name: "{autodesktop}\Latster Music Widget"; Filename: "{app}\latster-music-widget.exe"; Parameters: "settings"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\.latster"; ValueType: string; ValueName: ""; ValueData: "Latster.ThemePack"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\Latster.ThemePack"; ValueType: string; ValueName: ""; ValueData: "Latster Theme Pack"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Latster.ThemePack\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\latster-music-widget.exe,0"
Root: HKA; Subkey: "Software\Classes\Latster.ThemePack\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\latster-music-widget.exe"" ""settings"" ""%1"""

[UninstallRun]
Filename: "{app}\latster-music-widget.exe"; Parameters: "quit"; Flags: runhidden waituntilterminated skipifdoesntexist; RunOnceId: "QuitLatsterMusic"

[Run]
Filename: "{app}\latster-music-widget.exe"; Parameters: "settings"; Description: "{cm:LaunchProgram,Latster Music Widget}"; Flags: nowait postinstall skipifsilent unchecked

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  PrevExe: String;
  ResultCode: Integer;
begin
  PrevExe := ExpandConstant('{localappdata}\Latster\MusicWidget\latster-music-widget.exe');
  if FileExists(PrevExe) then
  begin
    Exec(PrevExe, 'quit', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Sleep(300);
  end;
  Result := '';
end;
