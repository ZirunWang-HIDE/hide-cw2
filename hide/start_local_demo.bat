@echo off
setlocal
cd /d "%~dp0"
echo [1/3] Starting local Flask auth backend (port 5000) in a new window...
start "HIDE Flask Auth Backend (5000)" cmd /k "cd /d "%~dp0auth_backend" && python app.py --host 127.0.0.1 --port 5000"

timeout /t 3 /nobreak >nul
echo [2/3] Starting local front-end server (http://127.0.0.1:8080)...
start "HIDE Local Frontend (8080)" cmd /k "cd /d "%~dp0" && python serve_local_demo.py --port 8080"

timeout /t 2 /nobreak >nul
echo [3/3] Opening browser at http://127.0.0.1:8080/ ...
start "" "http://127.0.0.1:8080/"
echo Demo is running. Demo accounts: warden/Warden123! (warden), anna/Anna123! (recorder), viewer/Viewer123! (viewer)
