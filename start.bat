@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Jalankan setup.bat dahulu & pause & exit /b 1)
start "Klip Studio AI" cmd /k ".venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000"
timeout /t 3 /nobreak >nul
start http://127.0.0.1:8000
