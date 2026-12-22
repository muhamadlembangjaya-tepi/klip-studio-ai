param([string]$ReuseModelFrom='')
$ErrorActionPreference='Stop'
$root=$PSScriptRoot
$logDir=Join-Path $root 'storage'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
Start-Transcript -Path (Join-Path $logDir 'setup-asr.log') -Append | Out-Null
try {
    $core=Join-Path $root '.venv\Scripts\python.exe'
    if(!(Test-Path -LiteralPath $core)){throw 'Install core studio first.'}
    $asr=Join-Path $root '.venv-asr\Scripts\python.exe'
    if(!(Test-Path -LiteralPath $asr)){
        & $core -m venv (Join-Path $root '.venv-asr')
        if($LASTEXITCODE -ne 0){throw 'ASR venv creation failed.'}
    }
    $ready=$false
    try {
        & $asr -c 'import faster_whisper, huggingface_hub, numpy'
        $ready=($LASTEXITCODE -eq 0)
    } catch {}
    if(!$ready){
        & $asr -m pip install --disable-pip-version-check 'faster-whisper>=1,<2'
        if($LASTEXITCODE -ne 0){throw 'ASR dependencies failed.'}
    }
    if(!$ReuseModelFrom){
        $previous=Join-Path $env:LOCALAPPDATA 'AutoKlipCuan-Studio\asr_models\small'
        if((Test-Path -LiteralPath (Join-Path $previous 'model.bin')) -and
           (Test-Path -LiteralPath (Join-Path $previous 'config.json')) -and
           (Test-Path -LiteralPath (Join-Path $previous 'tokenizer.json'))){
            $ReuseModelFrom=$previous
        }
    }
    $argsList=@((Join-Path $root 'asr_setup.py'),$root)
    if($ReuseModelFrom){$argsList+=@('--reuse',$ReuseModelFrom)}
    & $asr @argsList
    if($LASTEXITCODE -ne 0){throw 'ASR model provisioning failed. See storage/setup-asr.log.'}
    Write-Host 'AUTOKLIPCUAN ASR PROVISION PASS' -ForegroundColor Green
} finally {
    Stop-Transcript | Out-Null
}
