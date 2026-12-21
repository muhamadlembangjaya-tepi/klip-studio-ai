AUTOKLIPCUAN V2.0 — SMART INSTALLER / FRESH PC DEVELOPMENT CANDIDATE
This package uses the existing RC3 studio source. It does not include user data,
payment source, database secrets, virtual environments, videos, historical patches,
or AI model binaries. No alteration of klip-studio-ai or klip-studio-commercial.
Development-only: desktop license enforcement and real activation QC remain unfinished.
Do not publish to paid customers or upload into release catalog yet.

BUILD WINDOWS SETUP.EXE
Extract ZIP. Open PowerShell in the extracted directory:
powershell -NoProfile -ExecutionPolicy Bypass -File .\Build-Setup.ps1 -InstallCompiler
Inno Setup is located or installed via WinGet. Output:
dist\AutoKlipCuan-Setup-DEV.exe (unsigned development candidate).
No actual Windows compile was run in Linux. Inspect compiler output and test clean PC.
The build manifest validates core payload files. First install uses WinGet
for missing Python 3.12, FFmpeg and Deno and pip for lightweight dependencies.
Internet access and WinGet required if those tools are missing. Package IDs are
best-effort; installer stops if unavailable; install the missing tool manually then retry.
No installer binary, Windows runtime or Python wheels are embedded.

DIRECT POWERSHELL INSTALL (without compilation)
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1 -InstallMissingTools
Default fresh installation: %LOCALAPPDATA%\AutoKlipCuan-Studio
Will not overwrite an existing install folder. Source repositories stay untouched.
Creates a Python virtual environment, performs dependency/backend import and FFmpeg
subtitle filter preflight, then creates Desktop shortcut.
If a provision fails, files may be retained (not a successful installation).
Retry Provision.ps1 in the installed folder rather than overwriting existing user data:
powershell -NoProfile -ExecutionPolicy Bypass -File .\Provision.ps1 -InstallMissingTools
If WinGet tools are only visible after new Windows session, reopen terminal/session.

LAUNCHER
A compact Tk manager starts the existing FastAPI studio on localhost:8000 with
pythonw (no permanent console). Finish rendering/download jobs before stopping.
Port clash with old project: stop the other server first. No LAN exposure.
Windows launcher lifecycle and shortcut still require Windows QC.
Output/storage: %LOCALAPPDATA%\AutoKlipCuan-Studio\storage
Fresh install does not transfer old videos, projects or data. Retain existing project.

OPTIONAL ASR
Gemini/SRT/VTT text workflow and manual subtitle editing are included in core.
For automatic local Whisper transcription, optionally run from installed folder:
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install-Optional-ASR.ps1
Requires additional internet and disk (model approximately hundreds of MB).
Existing local small model directory may be reused with -ReuseModelFrom.
Optional ASR installation and actual transcription not tested on Windows here.
Adaptive AI/model intentionally not bundled; manual crop and static game framing remain.
Legacy UI remains as fallback, not an additional running application.
No code signing certificate, fresh-Windows final QC, upgrade/uninstall-data cleanup
or production license enforcement in this release candidate. Inno uninstaller removes
tracked program files; generated storage, model and environment may remain intentionally.

QC PERFORMED
Linux: all bundled Python/launcher source compiles, clean payload copy:
- RC3 root SPA, legacy route, and bundled fonts PASS.
- Full Gemini Markdown parsing PASS.
- Keyframe hold/smooth + ASS Pop/Bounce/Fade: 3 actual MP4 files 720x1280 PASS.
- No network or Supabase calls for QC; no user data copied.
Windows PowerShell, Inno Setup build, actual dependency installation, UI launch,
NVENC/QSV, real YouTube, optional Whisper and Windows clean-PC test pending.
