[Setup]
AppId=AutoKlipCuanStudioRC4QC
AppName=AutoKlipCuan Studio RC4 QC
AppVersion=2.0 RC4 Candidate
AppPublisher=AutoKlipCuan
DefaultDirName={localappdata}\AutoKlipCuan-Studio-RC4-QC
DefaultGroupName=AutoKlipCuan Studio RC4 QC
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
OutputDir=dist
OutputBaseFilename=AutoKlipCuan-Setup-RC4-DEV
Compression=lzma2
SolidCompression=yes
DisableProgramGroupPage=yes
UninstallDisplayName=AutoKlipCuan Studio RC4 (Development QC)
SetupLogging=yes

[Tasks]
Name: "autosubtitle"; Description: "Install Auto Subtitle (Whisper) - recommended; additional model download or local copy"; GroupDescription: "Optional components:"

[Files]
Source: "payload\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\AutoKlipCuan Studio RC4 QC"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: """{app}\launcher.pyw"""; WorkingDir: "{app}"
Name: "{userdesktop}\AutoKlipCuan Studio RC4 QC"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: """{app}\launcher.pyw"""; WorkingDir: "{app}"
Name: "{group}\Install or Repair Auto Subtitle"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\Install-Optional-ASR.ps1"""; WorkingDir: "{app}"

[Run]
Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: """{app}\launcher.pyw"""; WorkingDir: "{app}"; Description: "Open AutoKlipCuan Studio"; Flags: nowait postinstall skipifsilent

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if DirExists(ExpandConstant('{app}')) then
    Result := 'Existing directory found. This development candidate supports fresh install only. Choose a new folder; existing data is preserved.';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var ExitCode: Integer;
    PsExe: String;
begin
  if CurStep = ssPostInstall then begin
    PsExe := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
    WizardForm.StatusLabel.Caption := 'Preparing AutoKlipCuan Studio dependencies...';
    if not Exec(PsExe, '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\Provision.ps1') + '" -InstallMissingTools',
      ExpandConstant('{app}'), SW_SHOW, ewWaitUntilTerminated, ExitCode) then
      RaiseException('Could not start dependency installer.');
    if ExitCode <> 0 then
      RaiseException('Core dependency installer failed. See PowerShell output.');

    if WizardIsTaskSelected('autosubtitle') then begin
      WizardForm.StatusLabel.Caption := 'Preparing Auto Subtitle and loading the local Whisper model...';
      if not Exec(PsExe, '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\Install-Optional-ASR.ps1') + '"',
        ExpandConstant('{app}'), SW_SHOW, ewWaitUntilTerminated, ExitCode) then
        ExitCode := -1;
      if ExitCode <> 0 then begin
        Log('Optional ASR failed; core installed. Retry from Start Menu.');
        MsgBox('Auto Subtitle installation did not complete. Studio core is available. Use Install or Repair Auto Subtitle in the Start Menu to retry. See storage\setup-asr.log.', mbError, MB_OK);
      end else begin
        Log('Optional ASR model provisioning passed.');
      end;
    end;
  end;
end;
