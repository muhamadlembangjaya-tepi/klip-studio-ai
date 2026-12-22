param([switch]$InstallCompiler)
$ErrorActionPreference='Stop'
$manifest=Get-Content (Join-Path $PSScriptRoot 'payload-sha256.json') -Raw|ConvertFrom-Json
foreach($p in $manifest.PSObject.Properties){
    $f=Join-Path (Join-Path $PSScriptRoot 'payload') $p.Name
    if(!(Test-Path -LiteralPath $f) -or (Get-FileHash -LiteralPath $f -Algorithm SHA256).Hash -ne $p.Value){throw "Payload integrity failure: $($p.Name)"}
}
function Find-Compiler {
    if(Get-Command ISCC.exe -ErrorAction SilentlyContinue){return (Get-Command ISCC.exe).Source}
    foreach($base in @(${env:ProgramFiles(x86)},$env:ProgramFiles,$env:LOCALAPPDATA)){
        if($base){foreach($rel in @('Inno Setup 6\ISCC.exe','Inno Setup 7\ISCC.exe','Programs\Inno Setup 6\ISCC.exe','Programs\Inno Setup 7\ISCC.exe')){
            $p=Join-Path $base $rel
            if(Test-Path $p){return $p}
        }}
    }
    return $null
}
$iscc=Find-Compiler
if(-not $iscc -and $InstallCompiler){
    winget install --id JRSoftware.InnoSetup --exact --source winget --accept-package-agreements --accept-source-agreements
    if($LASTEXITCODE -ne 0){throw 'Compiler installation failed.'}
    $iscc=Find-Compiler
}
if(-not $iscc){throw 'Inno Setup compiler not found. Install it or rerun with -InstallCompiler.'}
& $iscc (Join-Path $PSScriptRoot 'AutoKlipCuan.iss')
if($LASTEXITCODE -ne 0){throw 'EXE build failed.'}
$exe=Join-Path $PSScriptRoot 'dist\AutoKlipCuan-Setup-RC4-DEV.exe'
Get-Item $exe | Select-Object Name,Length,FullName
Get-FileHash $exe -Algorithm SHA256
Write-Host 'SETUP BUILD PASS (UNSIGNED DEVELOPMENT CANDIDATE)' -ForegroundColor Green
