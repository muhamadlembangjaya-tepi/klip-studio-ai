param([string]$Destination=(Join-Path $env:LOCALAPPDATA 'AutoKlipCuan-Studio'),[switch]$InstallMissingTools)
$ErrorActionPreference='Stop'
if(Test-Path $Destination){throw 'Destination exists. This candidate is fresh-install only; no overwrite.'}
$manifest=Get-Content (Join-Path $PSScriptRoot 'payload-sha256.json') -Raw|ConvertFrom-Json
foreach($p in $manifest.PSObject.Properties){
    $f=Join-Path (Join-Path $PSScriptRoot 'payload') $p.Name
    if(!(Test-Path -LiteralPath $f) -or (Get-FileHash -LiteralPath $f -Algorithm SHA256).Hash -ne $p.Value){throw "Payload integrity failure: $($p.Name)"}
}
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'payload') -Destination $Destination -Recurse
try{
    & (Join-Path $Destination 'Provision.ps1') -InstallMissingTools:$InstallMissingTools
    $shell=New-Object -ComObject WScript.Shell
    $shortcut=$shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'AutoKlipCuan Studio.lnk'))
    $shortcut.TargetPath=Join-Path $Destination '.venv\Scripts\pythonw.exe'
    $shortcut.Arguments='"'+(Join-Path $Destination 'launcher.pyw')+'"'
    $shortcut.WorkingDirectory=$Destination
    $shortcut.Save()
    Write-Host 'FRESH INSTALL CANDIDATE PASS' -ForegroundColor Green
}catch{
    Write-Warning "Provision incomplete; files retained at $Destination for retry/inspection. Do not delete existing project data."
    throw
}
