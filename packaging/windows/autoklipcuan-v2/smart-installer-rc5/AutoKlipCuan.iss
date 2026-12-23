[Setup]
AppId=AutoKlipCuanStudioV2RC5QC
AppName=AutoKlipCuan Studio RC5 QC
AppVersion=2.0.0 RC5
AppPublisher=AutoKlipCuan
VersionInfoVersion=2.0.0.5
DefaultDirName={localappdata}\AutoKlipCuan-Studio-RC5-QC
DefaultGroupName=AutoKlipCuan RC5 QC
UsePreviousAppDir=no
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
OutputDir=dist
OutputBaseFilename=AutoKlipCuan-V2.0-RC5-Setup-DEV
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
DisableWelcomePage=no
UninstallDisplayName=AutoKlipCuan Studio RC5 QC
SetupLogging=yes
ChangesEnvironment=yes

[Tasks]
Name: "desktopicon"; Description: "Buat shortcut AutoKlipCuan di Desktop"; GroupDescription: "Shortcut:"
Name: "autosubtitle"; Description: "Auto Subtitle (Whisper) - disarankan; model diunduh hanya bila diperlukan"; GroupDescription: "Komponen AI opsional:"
Name: "smartfocus"; Description: "Smart Focus - deteksi wajah lokal"; GroupDescription: "Komponen AI opsional:"; Flags: unchecked

[Files]
Source: "Preflight.ps1"; Flags: dontcopy
Source: "payload\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "payload-sha256.json"; DestDir: "{app}"; DestName: "installed-payload-sha256.json"; Flags: ignoreversion

[Icons]
Name: "{group}\AutoKlipCuan RC5 QC"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: """{app}\launcher.pyw"""; WorkingDir: "{app}"
Name: "{userdesktop}\AutoKlipCuan RC5 QC"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: """{app}\launcher.pyw"""; WorkingDir: "{app}"; Tasks: desktopicon
Name: "{group}\Repair Auto Subtitle"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\Smart-Optional.ps1"" -Component ASR"; WorkingDir: "{app}"
Name: "{group}\Install or Repair Smart Focus"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\Smart-Optional.ps1"" -Component Focus"; WorkingDir: "{app}"

[Run]
Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: """{app}\launcher.pyw"""; WorkingDir: "{app}"; Description: "Buka AutoKlipCuan Studio"; Flags: nowait postinstall skipifsilent; Check: CoreReady

[UninstallDelete]
Type: files; Name: "{app}\core-ready.json"
Type: files; Name: "{app}\setup-pending.flag"
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\.venv-asr"
Type: filesandordirs; Name: "{app}\.venv-focus"
Type: filesandordirs; Name: "{app}\__pycache__"
Type: filesandordirs; Name: "{app}\ai_engine\__pycache__"

[Code]
var
  Ready: Boolean;

function PowerShellExe: String;
begin
  Result := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
end;

function CoreReady: Boolean;
begin
  Result := Ready and FileExists(ExpandConstant('{app}\core-ready.json')) and
    (not FileExists(ExpandConstant('{app}\setup-pending.flag')));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var ExitCode: Integer;
begin
  Result := '';
  Ready := False;
  ExtractTemporaryFile('Preflight.ps1');
  if not Exec(PowerShellExe, '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' +
      ExpandConstant('{tmp}\Preflight.ps1') + '" -AppRoot "' + ExpandConstant('{app}') + '"',
      ExpandConstant('{tmp}'), SW_HIDE, ewWaitUntilTerminated, ExitCode) then
    Result := 'Preflight could not start.'
  else if ExitCode <> 0 then
    Result := 'Setup preflight stopped. Close all Studio instances and inspect %TEMP%\AutoKlipCuan-setup-preflight.log. Existing application data is not deleted.';
end;

procedure InstallOptional(Component, LabelText, LogName: String);
var ExitCode: Integer;
begin
  WizardForm.StatusLabel.Caption := 'Menyiapkan ' + LabelText + '...';
  if not Exec(PowerShellExe, '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' +
      ExpandConstant('{app}\Smart-Optional.ps1') + '" -Component ' + Component,
      ExpandConstant('{app}'), SW_SHOW, ewWaitUntilTerminated, ExitCode) then
    ExitCode := -1;
  if ExitCode <> 0 then begin
    Log(LabelText + ' provisioning failed; core remains available.');
    MsgBox(LabelText + ' belum siap. Studio utama sudah tersedia. Ulangi dari Start Menu. Lihat storage\' + LogName, mbInformation, MB_OK);
  end else
    Log(LabelText + ' provisioning passed.');
end;

procedure CurStepChanged(CurStep: TSetupStep);
var ExitCode: Integer;
begin
  if CurStep = ssInstall then begin
    if not ForceDirectories(ExpandConstant('{app}')) then
      RaiseException('Could not prepare Studio directory.');
    if not SaveStringToFile(ExpandConstant('{app}\setup-pending.flag'), 'PENDING', False) then
      RaiseException('Could not mark setup pending.');
  end;
  if CurStep = ssPostInstall then begin
    WizardForm.StatusLabel.Caption := 'Memeriksa dan menyiapkan dependensi Studio...';
    if not Exec(PowerShellExe, '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' +
        ExpandConstant('{app}\Provision.ps1') + '" -InstallMissingTools',
        ExpandConstant('{app}'), SW_SHOW, ewWaitUntilTerminated, ExitCode) then
      ExitCode := -1;
    if (ExitCode <> 0) or (not FileExists(ExpandConstant('{app}\core-ready.json'))) or
       FileExists(ExpandConstant('{app}\setup-pending.flag')) then
      RaiseException('Core setup belum berhasil. Jangan buka Studio. Lihat storage\setup-core.log dan jalankan installer kembali.');
    Ready := True;
    if WizardIsTaskSelected('autosubtitle') then
      InstallOptional('ASR', 'Auto Subtitle', 'setup-asr.log');
    if WizardIsTaskSelected('smartfocus') then
      InstallOptional('Focus', 'Smart Focus', 'setup-focus.log');
  end;
end;

function InitializeUninstall: Boolean;
var ExitCode: Integer;
begin
  Result := False;
  if Exec(PowerShellExe, '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' +
      ExpandConstant('{app}\Check-Install.ps1') + '" -AppRoot "' + ExpandConstant('{app}') + '" -Mode Uninstall',
      ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, ExitCode) then
    Result := ExitCode = 0;
  if not Result then
    MsgBox('Close Studio and retry uninstall. Your local data and models will not be deleted.', mbError, MB_OK);
end;
