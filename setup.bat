@echo off
cd /d "%~dp0"
py -3 -m venv .venv
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto fail
where ffmpeg
where ffprobe
echo Pastikan FFmpeg dan FFprobe tersedia di PATH.
pause
exit /b 0
:fail
echo Setup gagal. Periksa instalasi Python.
pause
