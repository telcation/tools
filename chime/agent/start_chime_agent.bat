@echo off
rem ============================================================
rem  Chime agent launcher (classroom PC, Windows)
rem   start_chime_agent.bat        run in background (no window)
rem   start_chime_agent.bat test   play the chime once now
rem   start_chime_agent.bat list   show todays chime times
rem  To start automatically at sign-in, put a shortcut to this
rem  file in:  shell:startup  (Win+R -> shell:startup)
rem  Log: chime_agent.log in this folder
rem ============================================================
cd /d "%~dp0"
chcp 65001 >nul
set PY=py -3
where py >/dev/null 2>/dev/null || set PY=python
if /i "%~1"=="test" goto console
if /i "%~1"=="list" goto console
where pyw >/dev/null 2>/dev/null && (start "" pyw -3 "%~dp0chime_agent.py" & exit /b)
start "" pythonw "%~dp0chime_agent.py"
exit /b
:console
%PY% "%~dp0chime_agent.py" --%~1
pause
