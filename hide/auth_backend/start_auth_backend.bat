@echo off
setlocal
cd /d "%~dp0"
echo Starting HIDE local Flask Bearer auth backend on http://127.0.0.1:5000/api ...
python -c "import flask" 2>nul
if errorlevel 1 (
    echo Flask not installed - installing requirements...
    python -m pip install -r requirements.txt
)
if not exist logic_urls.json (
    echo WARNING: logic_urls.json missing. Copy logic_urls.example.json to logic_urls.json and paste your 5 Logic App trigger URLs.
)
python app.py --host 127.0.0.1 --port 5000
pause
