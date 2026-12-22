param(
    [string]$AppRoot="$env:LOCALAPPDATA\AutoKlipCuan-Studio",
    [string]$Media='',
    [ValidateSet('en','id','auto')][string]$Language='en'
)
$ErrorActionPreference='Stop'
$python=Join-Path $AppRoot '.venv\Scripts\python.exe'
if(!(Test-Path -LiteralPath $python)){throw "Core not installed: $AppRoot"}
$root=[Environment]::GetEnvironmentVariable('Path','Machine')+';'+[Environment]::GetEnvironmentVariable('Path','User')
$env:Path=$root+';'+$env:Path+';'+(Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links')
$temp=Join-Path ([System.IO.Path]::GetTempPath()) ("AKC-ASR-QC-"+[guid]::NewGuid())
New-Item -ItemType Directory -Path $temp | Out-Null
try {
    if(!$Media){
        # Real local spoken sample, not a mocked transcription. No user media required.
        Add-Type -AssemblyName System.Speech
        $voice=New-Object System.Speech.Synthesis.SpeechSynthesizer
        try {
            $Media=Join-Path $temp 'speech.wav'
            $voice.Rate=-1
            $voice.SetOutputToWaveFile($Media)
            $voice.Speak('This is a local video editing test. The studio creates subtitles from recorded speech. The test checks whether audio transcription works correctly.')
        } finally {
            $voice.Dispose()
        }
        $Language='en'
    }
    & $python (Join-Path $PSScriptRoot 'QC-Subtitle.py') --app-root $AppRoot --media $Media --language $Language
    if($LASTEXITCODE -ne 0){throw 'Actual ASR QC failed.'}
} finally {
    Remove-Item -LiteralPath $temp -Recurse -Force
}
