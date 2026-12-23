#!/bin/bash
# Запуск Prismora Launcher на macOS. Первый раз: правый клик по файлу -> Открыть.
cd "$(dirname "$0")"
PY="$(command -v python3)"
if [ -z "$PY" ]; then
  echo "Python не найден."
  echo "Поставь Python 3.12 с python.org/downloads (или выполни в Терминале: xcode-select --install)"
  echo "Потом запусти этот файл ещё раз."
  read -n 1 -s -r -p "Нажми любую клавишу..."
  exit 1
fi
if [ ! -d ".venv" ]; then
  echo "Подготовка, первый раз это занимает минуту..."
  "$PY" -m venv .venv || { echo "Не удалось создать окружение Python."; read -n 1 -s -r -p "Нажми любую клавишу..."; exit 1; }
fi
source .venv/bin/activate
pip install -q pywebview "minecraft-launcher-lib>=6.0" keyring pypresence certifi
python launcher.py
