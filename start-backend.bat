@echo off
chcp 65001 >nul
REM ============================================================
REM  study-planner backend launcher (STEP 1)
REM  Double-click this file to start the API server.
REM  Docs:  http://127.0.0.1:8756/docs
REM  Stop:  close this window, or press Ctrl+C
REM ============================================================

cd /d "%~dp0backend"

REM ---- MySQL connection settings ----
REM 请先复制 backend\.env.example 为 backend\.env 并填好 DB_PASSWORD / JWT_SECRET（不要写进本文件）
set DB_HOST=127.0.0.1
set DB_PORT=3306
set DB_USER=root
set DB_NAME=study_planner

REM DB_PASSWORD / JWT_SECRET 由 backend\.env 自动读取

echo.
echo Starting study-planner backend ...
echo Open in browser:  http://127.0.0.1:8756/docs
echo Press Ctrl+C to stop.
echo.

"..\.venv\Scripts\python.exe" -m uvicorn main:app --host 127.0.0.1 --port 8756

echo.
echo Server stopped. If you see red errors above, copy this whole window and send it to the assistant.
pause
