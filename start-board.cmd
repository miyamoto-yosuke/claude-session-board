@echo off
rem セッションボードのサーバーを起動して、ブラウザで開く（すでに起動していれば開くだけ）
setlocal
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% -X utf8 "%~dp0start.py"
