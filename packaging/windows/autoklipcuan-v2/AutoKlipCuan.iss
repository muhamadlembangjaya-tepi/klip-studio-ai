[Setup]
AppId=AutoKlipCuanStudioRC3Candidate
AppName=AutoKlipCuan Studio
AppVersion=2.0 RC3 Candidate
AppPublisher=AutoKlipCuan
DefaultDirName={localappdata}\AutoKlipCuan-Studio
DefaultGroupName=AutoKlipCuan Studio
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
OutputDir=dist
OutputBaseFilename=AutoKlipCuan-Setup-DEV
Compression=lzma2
SolidCompression=yes
DisableProgramGroupPage=yes
UninstallDisplayName=AutoKlipCuan Studio (Development Candidate)
[Files]
Source: "payload\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
[Icons]
Name: "{group}\AutoKlipCuan Studio"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: """{app}\launcher.pyw"""; WorkingDir: "{app}"
Name: "{userdesktop}\AutoKlipCuan Studio"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: """{app}\launcher.pyw"""; WorkingDir: "{app}"
[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if DirExists(ExpandConstant('{app}')) then
    Result := 'Existing directory found. This development candidate supports fresh install only.';
end;
procedure CurStepChanged(CurStep: TSetupStep);
var ExitCode: Integer;
begin
  if CurStep = ssPostInstall then begin
    if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
      '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\Provision.ps1') + '" -InstallMissingTools',
      ExpandConstant('{app}'), SW_SHOW, ewWaitUntilTerminated, ExitCode) then
      RaiseException('Could not start dependency installer.');
    if ExitCode <> 0 then
      RaiseException('Dependency installer failed. See PowerShell output. Do not launch until provisioning passes.');
  end;
end;
