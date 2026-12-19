@echo off
cd /d "%~dp0"

if not exist .env copy .env.example .env >nul
findstr /r /c:"^GROQ_API_KEY=gsk_" .env >nul
if not errorlevel 1 goto run

echo.
echo  ===== 第一次使用：請先設定 Groq 金鑰 =====
echo  等一下會打開記事本，請把第一行改成：
echo      GROQ_API_KEY=你的金鑰
echo  改好後按 Ctrl+S 存檔，關掉記事本，再雙擊一次這個檔案。
echo.
pause
notepad .env
exit /b

:run
set PYTHONHOME=C:\Users\a0973\AppData\Local\Programs\Python\Python313
set PYTHONIOENCODING=utf-8
set PY=C:\Users\a0973\.venvs\who-is-human\Scripts\python.exe
"%PY%" -c "import fastapi, aisuite, dotenv" 2>nul
if errorlevel 1 (
  echo  第一次執行，正在安裝需要的套件……
  "%PY%" -m pip install -r requirements.txt
)
echo.
echo  國民法官模擬器啟動中，大約 5 秒後瀏覽器會自動打開。
echo  玩的時候請不要關掉這個黑色視窗，要結束就直接關掉它。
echo  如果瀏覽器沒有打開，請自己輸入網址 http://127.0.0.1:7861
echo.
start "" cmd /c "timeout /t 5 >nul & start http://127.0.0.1:7861"
"%PY%" -m uvicorn app.main:app --host 127.0.0.1 --port 7861
echo.
echo  伺服器停止了。如果上面有錯誤訊息，請截圖給 Claude（記得遮掉金鑰）。
pause
