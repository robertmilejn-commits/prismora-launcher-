@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PY=
py --version >nul 2>nul && set PY=py
if not defined PY python --version >nul 2>nul && set PY=python
if not defined PY (
  echo Python не найден. Устанавливаю, подожди...
  winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
  echo.
  echo Готово. Закрой это окно и запусти файл ещё раз.
  pause
  exit /b
)
echo Подготовка, первый раз это занимает минуту...
%PY% -m pip install -q pywebview "minecraft-launcher-lib>=6.0" keyring pypresence certifi
%PY% launcher.py
pause
