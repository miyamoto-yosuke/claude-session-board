@echo off
rem 試し用のボード（4778番）を起動して、ブラウザで開く。編集中の board.html を、board.db の写しで見る。止めるときは、この窓で Ctrl+C
setlocal
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
start "" http://127.0.0.1:4778/
%PY% -X utf8 "%~dp0dev_board.py"
