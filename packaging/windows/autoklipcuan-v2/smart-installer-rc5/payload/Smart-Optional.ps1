param([Parameter(Mandatory=$true)][ValidateSet('ASR','Focus')][string]$Component)
$ErrorActionPreference='Stop'
$root=$PSScriptRoot
if(!(Test-Path -LiteralPath (Join-Path $root 'core-ready.json'))){throw 'Core setup is not ready.'}
$client=New-Object Net.Sockets.TcpClient
try{
    $ar=$client.BeginConnect('127.0.0.1',8000,$null,$null)
    if($ar.AsyncWaitHandle.WaitOne(500)){
        try{$client.EndConnect($ar)}catch{}
        if($client.Connected){throw 'Close Studio and active jobs before installing or repairing optional components.'}
    }
}finally{$client.Close()}
$storage=Join-Path $root 'storage'
New-Item -ItemType Directory -Force -Path $storage|Out-Null
# Invoke legacy components in a separate process (their transcript cannot conflict with ours).
$ps=Join-Path $PSHOME 'powershell.exe'
if($Component -eq 'ASR'){
    $argsList=@('-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',(Join-Path $root 'Install-Optional-ASR.ps1'))
    $dest=Join-Path $root 'asr_models\small'
    $model=Join-Path $env:LOCALAPPDATA 'AutoKlipCuan-Studio-RC4-HF1-QC\asr_models\small'
    if(!(Test-Path -LiteralPath $dest) -and (Test-Path -LiteralPath (Join-Path $model 'model.bin'))){
        $argsList+=@('-ReuseModelFrom',$model)
    }
    & $ps @argsList
    if($LASTEXITCODE -ne 0){throw 'Auto Subtitle setup failed. See storage/setup-asr.log.'}
}else{
    Start-Transcript -Path (Join-Path $storage 'setup-focus.log') -Append|Out-Null
    try{
        $focus=Join-Path $root '.venv-focus\Scripts\python.exe'
        $ready=Join-Path $root '.venv-focus\focus-ready.txt'
        $reuse=$false
        if((Test-Path -LiteralPath $focus) -and (Test-Path -LiteralPath $ready)){
            try{& $focus (Join-Path $root 'focus_probe.py');$reuse=($LASTEXITCODE -eq 0)}catch{}
        }
        if($reuse){Write-Host 'SMART FOCUS REUSED - detector health check PASS.'}
        else{
            & $ps -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $root 'Install-Optional-Focus.ps1')
            if($LASTEXITCODE -ne 0){throw 'Smart Focus setup failed.'}
        }
    }finally{Stop-Transcript|Out-Null}
}
Write-Host "$Component SMART OPTIONAL PASS" -ForegroundColor Green
