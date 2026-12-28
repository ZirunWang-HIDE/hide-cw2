@echo off
setlocal
cd /d "%~dp0"
title HIDE Local Demo Launcher

powershell -NoProfile -Command "if ((Test-NetConnection -ComputerName 127.0.0.1 -Port 5000 -WarningAction SilentlyContinue).TcpTestSucceeded) { exit 0 } else { exit 1 }" >/dev/null 2>&1
if %errorlevel%==0 (
    echo [1/3] Flask auth backend already running on port 5000 - reusing it.
) else (
    echo [1/3] Starting local Flask auth backend on port 5000...
    start "HIDE Flask Auth Backend (5000)" cmd /k "cd /d "%~dp0auth_backend" && python app.py --host 127.0.0.1 --port 5000"
    timeout /t 4 /nobreak >/dev/null
)

powershell -NoProfile -Command "if ((Test-NetConnection -ComputerName 127.0.0.1 -Port 8080 -WarningAction SilentlyContinue).TcpTestSucceeded) { exit 0 } else { exit 1 }" >/dev/null 2>&1
if %errorlevel%==0 (
    echo [2/3] Local front end already running on port 8080 - reusing it.
) else (
    echo [2/3] Starting local front-end server on http://127.0.0.1:8080 ...
    start "HIDE Local Frontend (8080)" cmd /k "cd /d "%~dp0" && python serve_local_demo.py --port 8080"
    timeout /t 3 /nobreak >/dev/null
)

echo [3/3] Opening http://127.0.0.1:8080/ in your browser...
start "" "http://127.0.0.1:8080/"
echo.
echo Demo accounts: warden / Warden123! (warden)  ^|  anna / Anna123! (recorder)  ^|  viewer / Viewer123! (viewer)
echo Keep this window or close it - the two server windows can stay open.
timeout /t 5 >/dev/null
