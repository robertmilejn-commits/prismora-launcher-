#!/bin/bash
# Сборка Prismora Launcher.app и PrismoraLauncher.dmg на macOS.
set -e
cd "$(dirname "$0")"
python3 -m venv .buildenv
source .buildenv/bin/activate
pip install -q pywebview "minecraft-launcher-lib>=6.0" keyring pypresence certifi pyinstaller
pyinstaller --noconfirm --clean --windowed --name "Prismora Launcher" \
  --icon prismora.icns --osx-bundle-identifier app.prismora.launcher \
  --add-data "ui:ui" --add-data "prismora.ico:." --add-data "prismora.icns:." \
  --collect-data minecraft_launcher_lib --collect-data certifi --collect-all webview \
  --collect-submodules keyring --hidden-import keyring.backends.macOS \
  launcher.py
codesign --force --deep --sign - "dist/Prismora Launcher.app" || true
rm -rf dist/dmg && mkdir -p dist/dmg
cp -R "dist/Prismora Launcher.app" dist/dmg/
ln -sf /Applications dist/dmg/Applications
hdiutil create -volname "Prismora Launcher" -srcfolder dist/dmg -ov -format UDZO dist/PrismoraLauncher.dmg
echo "Готово: dist/PrismoraLauncher.dmg"
