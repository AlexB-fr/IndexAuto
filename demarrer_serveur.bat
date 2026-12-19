@echo off
title IndexAuto Server
set "BASE=%~dp0"
echo [1/3] Arret de l'ancien serveur...
wscript.exe "%BASE%kill_port.vbs"
timeout /t 2 /nobreak >nul
echo [2/3] Demarrage du serveur...
where pythonw >nul 2>&1
if errorlevel 1 (
  start "" python "%BASE%web_interface_final.py"
) else (
  start "" pythonw "%BASE%web_interface_final.py"
)
timeout /t 4 /nobreak >nul
echo [3/3] Ouverture du navigateur...
start http://localhost:17999/
echo IndexAuto lance sur http://localhost:17999/
timeout /t 5 >nul
exit
