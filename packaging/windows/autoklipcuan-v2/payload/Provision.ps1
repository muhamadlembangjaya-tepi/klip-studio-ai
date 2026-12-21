param([switch]$InstallMissingTools)
$ErrorActionPreference='Stop'
$root=$PSScriptRoot
function Refresh-Path {
    $env:Path=[Environment]::GetEnvironmentVariable('Path','Machine')+';'+[Environment]::GetEnvironmentVariable('Path','User')+';'+$env:Path+';'+(Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links')
}
function Install-Tool([string]$id) {
    if(-not $InstallMissingTools){throw "Missing prerequisite: $id. Rerun provisioning with -InstallMissingTools."}
    if(-not (Get-Command winget -ErrorAction SilentlyContinue)){throw "winget not found; install prerequisite $id manually."}
    winget install --id $id --exact --source winget --accept-package-agreements --accept-source-agreements
    if($LASTEXITCODE -ne 0){throw "winget failed: $id"}
    Refresh-Path
}
function Find-Python {
    $paths=@((Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'))
    if(Get-Command py -ErrorAction SilentlyContinue){
        try { $p=& py -3.12 -c 'import sys; print(sys.executable)' 2>$null; if($LASTEXITCODE -eq 0){$paths+=@($p)} }catch{}
    }
    if(Get-Command python -ErrorAction SilentlyContinue){
        $paths+=(Get-Command python).Source
    }
    foreach($p in $paths){
        if($p -and (Test-Path -LiteralPath $p)){
            try { & $p -c 'import sys; assert sys.version_info[:2] in [(3,11),(3,12)]' 2>$null; if($LASTEXITCODE -eq 0){return $p} }catch{}
        }
    }
    return $null
}
Refresh-Path
$python=Find-Python
if(-not $python){Install-Tool 'Python.Python.3.12';$python=Find-Python}
if(-not $python){throw 'Python 3.11/3.12 not detected. Restart terminal and retry.'}
if(-not (Get-Command ffmpeg -ErrorAction SilentlyContinue) -or -not (Get-Command ffprobe -ErrorAction SilentlyContinue)){Install-Tool 'Gyan.FFmpeg'}
if(-not (Get-Command ffmpeg -ErrorAction SilentlyContinue) -or -not (Get-Command ffprobe -ErrorAction SilentlyContinue)){throw 'FFmpeg/ffprobe not detected. Restart Windows session and retry.'}
if(-not (Get-Command deno -ErrorAction SilentlyContinue)){Install-Tool 'DenoLand.Deno'}
if(-not (Get-Command deno -ErrorAction SilentlyContinue)){throw 'Deno not detected. Restart Windows session and retry.'}
$venv=Join-Path $root '.venv'
& $python -m venv $venv
if($LASTEXITCODE -ne 0){throw 'venv creation failed'}
$exe=Join-Path $venv 'Scripts\python.exe'
& $exe -m pip install --disable-pip-version-check -r (Join-Path $root 'requirements.txt')
if($LASTEXITCODE -ne 0){throw 'Dependency installation failed'}
Push-Location $root
try {
    & $exe -c 'import app, uvicorn, tkinter, yt_dlp'
    if($LASTEXITCODE -ne 0){throw 'Backend import failed'}
} finally {Pop-Location}
& $exe -c "import subprocess; p=subprocess.run(['ffmpeg','-hide_banner','-filters'],capture_output=True,text=True,check=True); assert 'subtitles' in p.stdout"
if($LASTEXITCODE -ne 0){throw 'FFmpeg build lacks subtitles/libass filter.'}
Write-Host 'AUTOKLIPCUAN STUDIO PROVISION PASS' -ForegroundColor Green
