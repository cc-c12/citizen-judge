@echo off
cd /d "%~dp0"
set PYTHONHOME=C:\Users\a0973\AppData\Local\Programs\Python\Python313
set PYTHONIOENCODING=utf-8
set PY=C:\Users\a0973\.venvs\who-is-human\Scripts\python.exe
echo.
echo  ===== 國民法官模擬器：自動壓力測試 =====
echo  用真正的 AI 問一批容易出錯的問題，結果存在 data\stress_report.md。
echo  每問一題就會存一次；AI 額度用完時會自動停下，已完成的結果不會不見。
echo.
echo  1. 只測一個案件（約 20 題，免費額度也跑得完）
echo  2. 全部案件（約 200 題，Groq 升級付費方案後再用）
echo.
set /p MODE=請輸入 1 或 2，按 Enter：
if "%MODE%"=="2" goto all
echo.
echo  案件代號：xinbei（殺夫案）、ktv（KTV 案）、xizhi（汐止案）、shengang（廠房案）、tainan（台南案）
set /p CASE=請輸入要測的案件代號，按 Enter：
"%PY%" -m scripts.stress_test --case %CASE% --quick
goto done
:all
"%PY%" -m scripts.stress_test
:done
echo.
if exist data\stress_report.md start notepad data\stress_report.md
echo  完成了。跟 Claude 說「好了」，它會直接讀報告。
pause
