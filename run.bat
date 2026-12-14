@echo off
chcp 65001 > nul
cd /d "%~dp0"

if not exist ".env" (
    echo [XATO] .env fayli topilmadi!
    echo .env.example faylidan nusxa olib .env yarating va BOT_TOKEN ni yozing.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [XATO] Virtual muhit (.venv) topilmadi!
    echo Avval: py -3 -m venv .venv ^&^& .venv\Scripts\pip install -r requirements.txt
    pause
    exit /b 1
)

".venv\Scripts\python.exe" main.py
pause
