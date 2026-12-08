@echo off
REM One-click start on Windows: makes a virtual env the first time, then opens the web page.
cd /d "%~dp0\.."
if not exist longtail\.venv (
  python -m venv longtail\.venv
  longtail\.venv\Scripts\python -m pip install -r longtail\requirements.txt
)
if not exist longtail\.env copy longtail\.env.example longtail\.env
start "" http://127.0.0.1:8010
longtail\.venv\Scripts\python -m longtail serve
