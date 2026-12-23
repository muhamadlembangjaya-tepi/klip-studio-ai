param(
    [Parameter(Mandatory=$true)][string]$Worktree,
    [Parameter(Mandatory=$true)][string]$ExpectedCommit,
    [Parameter(Mandatory=$true)][string]$BuildDir,
    [switch]$InstallCompiler
)
$ErrorActionPreference='Stop'
$head=git -C $Worktree rev-parse HEAD
if($LASTEXITCODE -ne 0 -or $head -ne $ExpectedCommit){throw 'Expected exact RC5 checkpoint. No changes made.'}
$branch=git -C $Worktree branch --show-current
if($LASTEXITCODE -ne 0 -or $branch -ne 'feature/autoklipcuan-motion-r2-20261223-203705'){throw 'Unexpected branch. No changes made.'}
$dirty=@(git -C $Worktree status --porcelain --untracked-files=all)
if($LASTEXITCODE -ne 0 -or $dirty.Count){throw 'Expected a clean worktree. No changes made.'}
$base='packaging/windows/autoklipcuan-v2'
$source=Join-Path $Worktree $base
$sourcePayload=Join-Path $source 'payload'
$manifestFile=Join-Path $source 'payload-sha256.json'
$manifest=Get-Content -LiteralPath $manifestFile -Raw|ConvertFrom-Json
$manifestHash=(Get-FileHash -LiteralPath $manifestFile -Algorithm SHA256).Hash
$build=[IO.Path]::GetFullPath($BuildDir).TrimEnd('\')
$profile=[IO.Path]::GetFullPath($env:USERPROFILE).TrimEnd('\')+'\'
if(!$build.StartsWith($profile,[StringComparison]::OrdinalIgnoreCase) -or
   $build.StartsWith(([IO.Path]::GetFullPath($env:LOCALAPPDATA).TrimEnd('\')+'\'),[StringComparison]::OrdinalIgnoreCase) -or
   $build.StartsWith(([IO.Path]::GetFullPath($Worktree).TrimEnd('\')+'\'),[StringComparison]::OrdinalIgnoreCase)){
    throw 'Use a new build folder under your user profile, outside the repository and installed apps.'
}
if(Test-Path -LiteralPath $build){throw "Build folder already exists: $build. Use -BuildDir to select a new folder; nothing will be overwritten."}
$must=@('app.py','akc_v2.py','akc_rc2.py','akc_cache.py','focus_worker.py','focus_probe.py','Install-Optional-Focus.ps1',
    'asr_setup.py','Install-Optional-ASR.ps1','Provision.ps1','requirements.txt','launcher.pyw','static/v2.html','static/v2.js','akc_motion.py','static/motion.js','static/motion-tiles.js','static/motion-impact.wav')
foreach($name in $must){if(!$manifest.PSObject.Properties[$name]){throw "Missing expected baseline payload: $name"}}
foreach($p in $manifest.PSObject.Properties){
    $rel=$p.Name
    if([IO.Path]::IsPathRooted($rel) -or $rel -match '(^|[\\/])\.\.([\\/]|$)' -or $rel -match '^(storage|asr_models|\.venv(?:-asr|-focus)?)([\\/]|$)'){throw "Unsafe manifest path: $rel"}
    $f=Join-Path $sourcePayload $rel
    if(!(Test-Path -LiteralPath $f -PathType Leaf) -or (Get-FileHash -LiteralPath $f -Algorithm SHA256).Hash -ne $p.Value){throw "Baseline integrity failure: $rel"}
    $blob=git -C $Worktree hash-object --no-filters "$f"
    if($LASTEXITCODE -ne 0){throw "Git hash failed: $rel"}
    $committed=git -C $Worktree rev-parse "HEAD:$base/payload/$($rel.Replace('\','/'))"
    if($LASTEXITCODE -ne 0 -or $blob -ne $committed){throw "Committed bytes differ: $rel"}
}
$bundle=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'bundle-sha256.json') -Raw|ConvertFrom-Json
foreach($p in $bundle.PSObject.Properties){
    $f=Join-Path $PSScriptRoot $p.Name
    if(!(Test-Path -LiteralPath $f -PathType Leaf) -or (Get-FileHash -LiteralPath $f).Hash -ne $p.Value){throw "Smart Installer patch integrity failure: $($p.Name)"}
}
Write-Host 'BASELINE AND PATCH INTEGRITY PASS' -ForegroundColor Green
function Find-Compiler {
    $cmd=Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if($cmd){return $cmd.Source}
    foreach($folder in @(${env:ProgramFiles(x86)},$env:ProgramFiles,$env:LOCALAPPDATA)){
        if($folder){foreach($rel in @('Inno Setup 6\ISCC.exe','Inno Setup 7\ISCC.exe','Programs\Inno Setup 6\ISCC.exe','Programs\Inno Setup 7\ISCC.exe')){
            $p=Join-Path $folder $rel
            if(Test-Path -LiteralPath $p){return $p}
        }}
    }
    return $null
}
$iscc=Find-Compiler
if(!$iscc -and $InstallCompiler){
    if(!(Get-Command winget.exe -ErrorAction SilentlyContinue)){throw 'Install Inno Setup first.'}
    & winget.exe install --id JRSoftware.InnoSetup --exact --source winget --accept-package-agreements --accept-source-agreements --disable-interactivity
    if($LASTEXITCODE -ne 0){throw 'Inno Setup installation failed.'}
    $iscc=Find-Compiler
}
if(!$iscc){throw 'Inno Setup not found. Rerun with -InstallCompiler.'}
$payload=Join-Path $build 'payload'
New-Item -ItemType Directory -Path $build|Out-Null
New-Item -ItemType Directory -Path $payload|Out-Null
foreach($p in $manifest.PSObject.Properties){
    $dest=Join-Path $payload $p.Name
    New-Item -ItemType Directory -Path (Split-Path $dest) -Force|Out-Null
    Copy-Item -LiteralPath (Join-Path $sourcePayload $p.Name) -Destination $dest
}
foreach($name in @('Provision.ps1','Verify-Core.py','Smart-Optional.ps1','Check-Install.ps1','smart-install.id')){
    $p=Join-Path (Join-Path $PSScriptRoot 'payload') $name
    Copy-Item -LiteralPath $p -Destination (Join-Path $payload $name) -Force
    $hash=(Get-FileHash -LiteralPath (Join-Path $payload $name)).Hash.ToLower()
    if($manifest.PSObject.Properties[$name]){$manifest.PSObject.Properties[$name].Value=$hash}
    else{$manifest|Add-Member -NotePropertyName $name -NotePropertyValue $hash}
}
# Preserve current launcher design; only refresh newly installed tool PATH and block a failed core setup.
$launch=Join-Path $payload 'launcher.pyw'
$text=[IO.File]::ReadAllText($launch)
$anchor=[regex]'(?m)^os\.chdir\(ROOT\)\r?$'
if($anchor.Matches($text).Count -ne 1){throw 'Launcher anchor not found. Build stage only; repository untouched.'}
$insert=@'
os.chdir(ROOT)
if os.name == "nt":
    import winreg
    paths = []
    for hive, key in (
        (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        (winreg.HKEY_CURRENT_USER, r"Environment"),
    ):
        try:
            with winreg.OpenKey(hive, key) as handle:
                value, _ = winreg.QueryValueEx(handle, "Path")
                paths.append(os.path.expandvars(value))
        except OSError:
            pass
    paths.extend([os.environ.get("PATH", ""), os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Microsoft\WinGet\Links")])
    os.environ["PATH"] = os.pathsep.join(p for p in paths if p)
if not (ROOT / "core-ready.json").is_file() or (ROOT / "setup-pending.flag").exists():
    _guard = tk.Tk()
    _guard.withdraw()
    messagebox.showerror("AutoKlipCuan", "Setup core belum selesai. Jalankan kembali installer.")
    _guard.destroy()
    raise SystemExit(1)
'@
$text=$anchor.Replace($text,$insert.Replace("`r`n","`n"),1)
[IO.File]::WriteAllText($launch,$text.Replace("`r`n","`n"),[Text.UTF8Encoding]::new($false))
$manifest.'launcher.pyw'=(Get-FileHash -LiteralPath $launch).Hash.ToLower()
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'AutoKlipCuan.iss') -Destination (Join-Path $build 'AutoKlipCuan.iss')
Copy-Item -LiteralPath (Join-Path $payload 'Check-Install.ps1') -Destination (Join-Path $build 'Preflight.ps1')
$outManifest=Join-Path $build 'payload-sha256.json'
[IO.File]::WriteAllText($outManifest,($manifest|ConvertTo-Json -Depth 10).Replace("`r`n","`n"),[Text.UTF8Encoding]::new($false))
foreach($p in $manifest.PSObject.Properties){
    $f=Join-Path $payload $p.Name
    if((Get-FileHash -LiteralPath $f).Hash -ne $p.Value){throw "Build integrity failure: $($p.Name)"}
}
if(@(Get-ChildItem -LiteralPath $payload -Recurse -File -Force).Count -ne @($manifest.PSObject.Properties).Count){
    throw 'Unexpected file count in installer staging.'
}
if((Get-FileHash -LiteralPath $manifestFile).Hash -ne $manifestHash){throw 'Source changed during staging.'}
Write-Host 'SMART INSTALLER PAYLOAD PASS' -ForegroundColor Green
Write-Host 'Compiling unsigned development installer...'
& $iscc (Join-Path $build 'AutoKlipCuan.iss')
if($LASTEXITCODE -ne 0){throw 'Windows compiler failed. Build stage retained; Git repository untouched.'}
$exe=Join-Path $build 'dist\AutoKlipCuan-V2.0-RC5-Setup-DEV.exe'
if(!(Test-Path -LiteralPath $exe)){throw 'Expected installer missing.'}
$hash=(Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash
@("SOURCE COMMIT: $head","BRANCH: $branch","SHA256: $hash","STATUS: UNSIGNED DEVELOPMENT CANDIDATE - NOT FOR CUSTOMER DISTRIBUTION")|
    Set-Content -LiteralPath (Join-Path $build 'BUILD-INFO.txt') -Encoding UTF8
$after=@(git -C $Worktree status --porcelain --untracked-files=all)
if($LASTEXITCODE -ne 0 -or $after.Count){throw 'Repository changed unexpectedly during build. Investigate before release.'}
Write-Host '=== SMART INSTALLER BUILD PASS (UNSIGNED DEV) ===' -ForegroundColor Green
Get-Item -LiteralPath $exe|Select-Object Name,Length,FullName
Write-Host "SHA256: $hash"
Write-Host 'GIT CHANGED: NO | PUSH: NO | DATABASE CHANGED: NO | CURRENT INSTALL CHANGED: NO | RELEASE: NO'
