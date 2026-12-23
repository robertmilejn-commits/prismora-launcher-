@echo off
chcp 65001 >nul
echo Сбрасываю кэш значков Windows. Экран на секунду мигнёт.
ie4uinit.exe -ClearIconCache >nul 2>nul
ie4uinit.exe -show >nul 2>nul
taskkill /IM explorer.exe /F >nul 2>nul
del /A /Q "%localappdata%\IconCache.db" >nul 2>nul
del /A /F /Q "%localappdata%\Microsoft\Windows\Explorer\iconcache*" >nul 2>nul
start explorer.exe
echo Готово. Если у exe всё ещё старая иконка, пересобери его через Build-installer.bat.
pause
