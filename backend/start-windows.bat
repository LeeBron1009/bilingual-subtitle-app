@echo off
chcp 65001 >nul
cd /d %~dp0
echo === 雙語字幕後端（Windows）===
where python >nul 2>nul
if errorlevel 1 (
  echo 找不到 Python，請先照 README 安裝 Python 3.11 以上，安裝時勾選 Add python.exe to PATH。
  pause
  exit /b 1
)
where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo 找不到 ffmpeg，請照 README 用 winget install Gyan.FFmpeg 安裝後重開視窗。
  pause
  exit /b 1
)
if not exist .venv (
  echo 第一次啟動：建立虛擬環境並安裝套件，需要幾分鐘...
  python -m venv .venv
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\python -m pip install -r requirements.txt
)
if "%SUBTITLE_APP_PASSWORD%"=="" (
  set /p SUBTITLE_APP_PASSWORD=請輸入你自己設的後端密碼（前端要填同一個）: 
)
echo 後端啟動中：http://127.0.0.1:8765  （關閉這個視窗就停止）
.venv\Scripts\python app.py
pause
