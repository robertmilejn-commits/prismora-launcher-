@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PY=
py --version >nul 2>nul && set PY=py
if not defined PY python --version >nul 2>nul && set PY=python
if not defined PY goto nopy
echo [1/3] Ставлю нужные библиотеки...
%PY% -m pip install pywebview "minecraft-launcher-lib>=6.0" keyring pypresence certifi pyinstaller > build.log 2>&1
%PY% make-version.py >> build.log 2>&1
echo [2/3] Собираю exe, это займёт несколько минут. Не закрывай окно...
%PY% -m PyInstaller --noconfirm --clean --onefile --noconsole --name PrismoraLauncher --icon prismora.ico --version-file version_info.txt --add-data "ui;ui" --add-data "prismora.ico;." --collect-data minecraft_launcher_lib --collect-all webview --collect-submodules keyring --hidden-import keyring.backends.Windows launcher.py >> build.log 2>&1
if not exist "dist\PrismoraLauncher.exe" goto fail
if exist build rmdir /s /q build
echo.
echo [OK] Готово: dist\PrismoraLauncher.exe
start "" explorer "%~dp0dist"
echo.
echo [3/3] Ищу Inno Setup для установщика...
set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%LocalAppData%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" goto noinno
"%ISCC%" installer.iss >> build.log 2>&1
if exist "Output\PrismoraLauncher_Setup.exe" (echo [OK] Установщик: Output\PrismoraLauncher_Setup.exe) else (echo Установщик не получился, смотри build.log)
goto end
:noinno
echo Inno Setup не найден. Программа уже готова: dist\PrismoraLauncher.exe
echo Для установщика поставь Inno Setup (бесплатно): https://jrsoftware.org/isdl.php
echo и снова запусти этот файл.
goto end
:nopy
echo Python не найден. Сначала один раз запусти файл Start.bat.
goto end
:fail
echo.
echo [ОШИБКА] Файл dist\PrismoraLauncher.exe не создан. Последние строки журнала:
echo ------------------------------------------------------------
powershell -NoProfile -Command "Get-Content build.log -Tail 15"
echo ------------------------------------------------------------
echo Сделай скриншот этого окна и пришли мне. Полный журнал: build.log
echo Если ошибок в журнале нет, а файла нет, его мог удалить антивирус:
echo Безопасность Windows - Защита от вирусов - Журнал защиты - Разрешить, и добавь эту папку в исключения.
:end
echo.
pause
