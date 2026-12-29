@echo off
rem ボードのサーバー（4777番）を入れ直す。server.py などの Python を直したあとに使う
setlocal
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% -X utf8 "%~dp0restart.py"
pause
