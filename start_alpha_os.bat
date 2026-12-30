@echo off
chcp 65001 >nul
cd /d "E:\A-Share-Alpha-OS"
echo ============================================================
echo   A-Share Alpha OS v4.0 - Autonomous Self-Evolving Terminal
echo   Storage: E:\A-Share-Alpha-OS\evolution
echo   URL:     http://127.0.0.1:8788
echo ============================================================
start "" "http://127.0.0.1:8788"
python "E:\A-Share-Alpha-OS\server.py" --port 8788
pause
