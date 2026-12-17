@echo off
rem 一鍵啟動（開發用假登入）。需要 Python 3.13+。開啟 http://localhost:8000 ，用 admin 登入。
chcp 65001 >nul
cd /d "%~dp0backend"
if not exist .venv ( py -3 -m venv .venv && .venv\Scripts\pip install -q -e . )
if "%AUTH_DEV%"=="" set AUTH_DEV=1
if "%ADMIN_ACCOUNTS%"=="" set ADMIN_ACCOUNTS=admin
if not exist ..\data\app.db .venv\Scripts\python -m scripts.import_template ..\templates\年報範本.docx ..\templates\章節對照清單.xlsx --name "股東會年報（114 年版）"
.venv\Scripts\uvicorn app.main:app --host 0.0.0.0 --port 8000
