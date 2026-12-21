param([string]$ReuseModelFrom='')
$ErrorActionPreference='Stop'
$root=$PSScriptRoot
$core=Join-Path $root '.venv\Scripts\python.exe'
if(!(Test-Path $core)){throw 'Install the core studio first.'}
& $core -m venv (Join-Path $root '.venv-asr')
if($LASTEXITCODE -ne 0){throw 'ASR venv creation failed'}
$asr=Join-Path $root '.venv-asr\Scripts\python.exe'
& $asr -m pip install --disable-pip-version-check 'faster-whisper>=1,<2'
if($LASTEXITCODE -ne 0){throw 'ASR dependencies failed'}
$model=Join-Path $root 'asr_models\small'
if($ReuseModelFrom){
    foreach($name in @('model.bin','config.json','tokenizer.json')){if(!(Test-Path (Join-Path $ReuseModelFrom $name))){throw 'Source model incomplete.'}}
    if(Test-Path $model){throw 'Model destination exists. Refusing overwrite.'}
    New-Item -ItemType Directory -Force -Path (Split-Path $model)|Out-Null
    Copy-Item -LiteralPath $ReuseModelFrom -Destination $model -Recurse
}else{
    & $asr -c "import sys; from huggingface_hub import snapshot_download; snapshot_download('Systran/faster-whisper-small',local_dir=sys.argv[1])" $model
    if($LASTEXITCODE -ne 0){throw 'Model download failed'}
}
foreach($name in @('model.bin','config.json','tokenizer.json')){if(!(Test-Path (Join-Path $model $name))){throw 'Model incomplete.'}}
Write-Host 'ASR files installed; run transcription QC before use.' -ForegroundColor Green
