param(
    [Parameter(Mandatory=$true)][string]$AppRoot,
    [ValidateSet('Install','Uninstall')][string]$Mode='Install'
)
$ErrorActionPreference='Stop'
$root=[IO.Path]::GetFullPath($AppRoot).TrimEnd('\')
$expected=[IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA 'AutoKlipCuan-Studio-RC5-QC')).TrimEnd('\')
$log=Join-Path $env:TEMP 'AutoKlipCuan-setup-preflight.log'
Start-Transcript -Path $log -Append|Out-Null
try{
    if($root -ne $expected){throw "Unexpected install location: $root"}
    if(Test-Path -LiteralPath $root){
        if((Get-Item -LiteralPath $root -Force).Attributes -band [IO.FileAttributes]::ReparsePoint){throw 'Install root is a junction/symlink.'}
    }
    # The app is always local on port 8000. Never terminate user's active jobs.
    $client=New-Object Net.Sockets.TcpClient
    try{
        $ar=$client.BeginConnect('127.0.0.1',8000,$null,$null)
        if($ar.AsyncWaitHandle.WaitOne(500)){
            try{$client.EndConnect($ar)}catch{}
            if($client.Connected){throw 'Port 8000 is active. Close all Studio instances and retry.'}
        }
    } finally {$client.Close()}
    $prefix=$root+'\'
    $running=@(Get-CimInstance Win32_Process|Where-Object{
        $_.Name -match '^(pythonw?|ffmpeg|ffprobe|deno)\.exe$' -and
        (($_.ExecutablePath -and $_.ExecutablePath.StartsWith($prefix,[StringComparison]::OrdinalIgnoreCase)) -or
         ($_.CommandLine -and $_.CommandLine.IndexOf($prefix,[StringComparison]::OrdinalIgnoreCase) -ge 0))
    })
    if($running.Count){throw 'Studio runtime is still active. Close it before setup.'}
    if($Mode -eq 'Uninstall'){
        # Only the Inno-generated runtime folders are removed. Refuse links rather than
        # allowing recursive directory removal to traverse an unexpected link.
        foreach($name in @('.venv','.venv-asr','.venv-focus','__pycache__','ai_engine\__pycache__')){
            $generated=Join-Path $root $name
            if(Test-Path -LiteralPath $generated){
                $items=@(Get-Item -LiteralPath $generated -Force)+@(Get-ChildItem -LiteralPath $generated -Force -Recurse)
                if($items|Where-Object{$_.Attributes -band [IO.FileAttributes]::ReparsePoint}){throw "Runtime link found: $name. Inspect before uninstall."}
            }
        }
        Write-Host 'UNINSTALL PREFLIGHT PASS';return
    }
    if(!(Test-Path -LiteralPath $root)){Write-Host 'FRESH INSTALL PREFLIGHT PASS';return}
    foreach($name in @('storage','asr_models','.venv','.venv-asr','.venv-focus')){
        $dir=Join-Path $root $name
        if((Test-Path -LiteralPath $dir) -and ((Get-Item -LiteralPath $dir -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw "Unexpected link: $name"}
    }
    $marker=Join-Path $root 'smart-install.id'
    $oldManifest=Join-Path $root 'installed-payload-sha256.json'
    if(!(Test-Path -LiteralPath $marker)){
        # A previous clean uninstall may leave only preserved local data.
        $items=@(Get-ChildItem -LiteralPath $root -Force)
        $unexpected=@($items|Where-Object{$_.Name -notin @('storage','asr_models') -or ($_.Attributes -band [IO.FileAttributes]::ReparsePoint)})
        if($unexpected.Count){throw 'An unrelated or incomplete older installation occupies the stable path. Existing data not modified.'}
        Write-Host 'FRESH INSTALL WITH PRESERVED DATA PREFLIGHT PASS';return
    }
    if((Get-Content -LiteralPath $marker -Raw).Trim() -ne 'AutoKlipCuanStudioV2RC5QC'){throw 'Unknown installation identity.'}
    if(!(Test-Path -LiteralPath $oldManifest)){throw 'Previous install manifest missing; do not overwrite existing files.'}
    $old=Get-Content -LiteralPath $oldManifest -Raw|ConvertFrom-Json
    # Archive previous installer-managed files. Never copy/remove media or models.
    $snapshot=Join-Path $root ('storage\installer-backups\payload-'+(Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
    $entries=@()
    foreach($p in $old.PSObject.Properties){
        $rel=$p.Name
        if([IO.Path]::IsPathRooted($rel) -or $rel -match '(^|[\\/])\.\.([\\/]|$)' -or $rel -match '^(storage|asr_models|\.venv(?:-asr|-focus)?)([\\/]|$)'){
            throw "Unsafe previous manifest entry: $rel"
        }
        $f=[IO.Path]::GetFullPath((Join-Path $root $rel))
        if(!$f.StartsWith($prefix,[StringComparison]::OrdinalIgnoreCase)){throw "Invalid previous payload path: $rel"}
        if(!(Test-Path -LiteralPath $f -PathType Leaf)){throw "Previous payload file missing: $rel"}
        if((Get-FileHash -LiteralPath $f -Algorithm SHA256).Hash -ne $p.Value){throw "Modified previous payload: $rel; preserve it before upgrading."}
        $entries+=@([pscustomobject]@{Source=$f;Relative=$rel;Hash=$p.Value})
    }
    if(!$entries.Count){throw 'Empty previous manifest.'}
    foreach($item in $entries){
        $dest=Join-Path $snapshot $item.Relative
        New-Item -ItemType Directory -Path (Split-Path $dest) -Force|Out-Null
        Copy-Item -LiteralPath $item.Source -Destination $dest
        if((Get-FileHash -LiteralPath $dest).Hash -ne $item.Hash){throw 'Upgrade backup hash mismatch.'}
    }
    Copy-Item -LiteralPath $oldManifest -Destination (Join-Path $snapshot 'installed-payload-sha256.json')
    Write-Host "UPDATE PREFLIGHT PASS | Previous payload archived: $snapshot"
}finally{Stop-Transcript|Out-Null}
