$ErrorActionPreference='Stop'
$root=$PSScriptRoot
$core=Join-Path $root '.venv\Scripts\python.exe'
$envdir=Join-Path $root '.venv-focus'
$py=Join-Path $envdir 'Scripts\python.exe'
$ready=Join-Path $envdir 'focus-ready.txt'
if(!(Test-Path -LiteralPath $core)){throw 'Core Studio must be installed first.'}
if(!(Test-Path -LiteralPath $py)){
    & $core -m venv $envdir
    if($LASTEXITCODE -ne 0){throw 'Focus environment creation failed.'}
}
if(Test-Path -LiteralPath $ready){Remove-Item -LiteralPath $ready -Force}
& $py -m pip install --disable-pip-version-check --only-binary=:all: 'opencv-python-headless>=4.10,<5'
if($LASTEXITCODE -ne 0){throw 'Smart Focus dependency failed.'}
$probe=Join-Path $root 'focus_probe.py'
& $py $probe
if($LASTEXITCODE -ne 0){throw 'Smart Focus detector load failed.'}
[IO.File]::WriteAllText($ready,'SMART FOCUS DETECTOR LOAD PASS',[Text.UTF8Encoding]::new($false))
Write-Host 'SMART FOCUS PROVISION PASS' -ForegroundColor Green
