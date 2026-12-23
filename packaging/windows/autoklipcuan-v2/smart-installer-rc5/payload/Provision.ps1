param([switch]$InstallMissingTools)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$storage = Join-Path $root 'storage'
New-Item -ItemType Directory -Force -Path $storage | Out-Null
$log = Join-Path $storage 'setup-core.log'
Start-Transcript -Path $log -Append | Out-Null
try {
    $installedManifest=Get-Content -LiteralPath (Join-Path $root 'installed-payload-sha256.json') -Raw|ConvertFrom-Json
    foreach($p in $installedManifest.PSObject.Properties){
        $rel=$p.Name
        if([IO.Path]::IsPathRooted($rel) -or $rel -match '(^|[\\/])\.\.([\\/]|$)'){throw "Unsafe installed manifest path: $rel"}
        $f=Join-Path $root $rel
        if(!(Test-Path -LiteralPath $f -PathType Leaf) -or (Get-FileHash -LiteralPath $f -Algorithm SHA256).Hash -ne $p.Value){throw "Installed payload integrity failure: $rel"}
    }
    Write-Host 'INSTALLED PAYLOAD INTEGRITY PASS'
    function Refresh-Path {
        $env:Path = [Environment]::ExpandEnvironmentVariables(
            ([Environment]::GetEnvironmentVariable('Path','Machine')+';'+
             [Environment]::GetEnvironmentVariable('Path','User')+';'+$env:Path+';'+
             (Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links'))
        )
    }
    function Invoke-ToolInstall([string]$id) {
        if (!$InstallMissingTools) { throw "Missing prerequisite: $id" }
        if (!(Get-Command winget.exe -ErrorAction SilentlyContinue)) {
            throw "Windows Package Manager (App Installer) is required to install $id."
        }
        Write-Host "Installing missing prerequisite: $id"
        & winget.exe install --id $id --exact --source winget --accept-package-agreements --accept-source-agreements --disable-interactivity
        if ($LASTEXITCODE -ne 0) { throw "winget failed: $id ($LASTEXITCODE)" }
        Refresh-Path
    }
    function Test-Python([string]$path) {
        if (!$path -or !(Test-Path -LiteralPath $path -PathType Leaf)) { return $false }
        try {
            & $path -c 'import sys; assert sys.version_info[:2] in [(3,11),(3,12)]' 2>$null
            return ($LASTEXITCODE -eq 0)
        } catch { return $false }
    }
    function Find-Python {
        $paths = @(
            (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'),
            (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python311\python.exe')
        )
        if (Get-Command py.exe -ErrorAction SilentlyContinue) {
            foreach ($v in @('-3.12','-3.11')) {
                try {
                    $p = & py.exe $v -c 'import sys; print(sys.executable)' 2>$null
                    if ($LASTEXITCODE -eq 0) { $paths += @($p) }
                } catch {}
            }
        }
        $cmd=Get-Command python.exe -ErrorAction SilentlyContinue
        if($cmd -and $cmd.Source -notlike '*\Microsoft\WindowsApps\*') {$paths += $cmd.Source}
        foreach ($p in $paths) { if (Test-Python $p) { return $p } }
        return $null
    }
    function Test-Tool([string]$name,[string]$arg) {
        $cmd=Get-Command ($name+'.exe') -ErrorAction SilentlyContinue
        if(!$cmd){return $false}
        try { & $cmd.Source $arg 2>$null | Out-Null; return ($LASTEXITCODE -eq 0) }
        catch { return $false }
    }
    Refresh-Path
    $venv=Join-Path $root '.venv'
    $exe=Join-Path $venv 'Scripts\python.exe'
    $ready=Join-Path $root 'core-ready.json'
    $req=Join-Path $root 'requirements.txt'
    $reqHash=(Get-FileHash -LiteralPath $req -Algorithm SHA256).Hash.ToLower()
    $previous=$null
    if(Test-Path -LiteralPath $ready){
        try{$previous=Get-Content -LiteralPath $ready -Raw|ConvertFrom-Json}catch{}
        Remove-Item -LiteralPath $ready -Force
    }
    if(!(Test-Python $exe)){
        $python=Find-Python
        if(!$python){Invoke-ToolInstall 'Python.Python.3.12';$python=Find-Python}
        if(!$python){throw 'No supported Python found after installation.'}
        if(Test-Path -LiteralPath $venv){
            $recovery=Join-Path $storage ('installer-backups\runtime-'+(Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
            New-Item -ItemType Directory -Path (Split-Path $recovery) -Force|Out-Null
            Move-Item -LiteralPath $venv -Destination $recovery
            Write-Host "Previous invalid environment preserved: $recovery"
        }
        & $python -m venv $venv
        if($LASTEXITCODE -ne 0 -or !(Test-Python $exe)){throw 'Core venv creation failed.'}
    }elseif($previous.requirements_sha256 -eq $reqHash){
        Write-Host 'Existing core Python detected.'
    }
    if(!(Test-Tool 'ffmpeg' '-version') -or !(Test-Tool 'ffprobe' '-version')) {
        Invoke-ToolInstall 'Gyan.FFmpeg'
    }
    if(!(Test-Tool 'deno' '--version')){Invoke-ToolInstall 'DenoLand.Deno'}
    if(!(Test-Tool 'ffmpeg' '-version') -or !(Test-Tool 'ffprobe' '-version') -or !(Test-Tool 'deno' '--version')){
        throw 'Tools not visible after installation. Restart Windows if needed, then rerun Setup.'
    }
    function Test-Core {
        try{
            & $exe -m pip check | Out-Host
            if($LASTEXITCODE -ne 0){return $false}
            & $exe (Join-Path $root 'Verify-Core.py') | Out-Host
            return ($LASTEXITCODE -eq 0)
        }catch{return $false}
    }
    $healthy=$false
    if($previous -and $previous.requirements_sha256 -eq $reqHash){
        $healthy=Test-Core
    }
    if(!$healthy){
        & $exe -m pip install --disable-pip-version-check -r $req
        if($LASTEXITCODE -ne 0){throw 'Core dependency installation failed.'}
        if(!(Test-Core)){throw 'Core health check failed. See setup-core.log.'}
    }else{Write-Host 'CORE REUSED - no pip installation needed.'}
    @{requirements_sha256=$reqHash;status='READY'} | ConvertTo-Json -Compress |
        ForEach-Object {[IO.File]::WriteAllText($ready,$_,[Text.UTF8Encoding]::new($false))}
    $pending=Join-Path $root 'setup-pending.flag'
    if(Test-Path -LiteralPath $pending){Remove-Item -LiteralPath $pending -Force}
    Write-Host 'AUTOKLIPCUAN SMART CORE PASS' -ForegroundColor Green
} finally {
    Stop-Transcript | Out-Null
}
