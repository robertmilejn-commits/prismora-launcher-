"""Показ лаунчера и игры в Discord (Rich Presence).

Нужен Application ID из discord.com/developers/applications. Название этого приложения
Discord показывает как название игры. Иконка берётся из Rich Presence -> Art Assets (ключ "logo").
Все ошибки гасятся: если Discord не запущен, лаунчер просто работает дальше.
"""
import re
import threading
import time

try:
    from pypresence import Presence
except Exception:  # библиотека не установлена
    Presence = None

LARGE_KEY = "logo"


class Discord:
    def __init__(self):
        self._enabled = False
        self._app_id = ""
        self._want = None      # что показать сейчас
        self._shown = None     # что уже показано
        self._rpc = None
        self._status = "off"
        self._wake = threading.Event()
        self._thread = None
        self._lock = threading.Lock()
        self._drop_flag = False

    def configure(self, enabled, app_id):
        app_id = re.sub(r"\D", "", str(app_id or ""))
        with self._lock:
            changed = (bool(enabled), app_id) != (self._enabled, self._app_id)
            self._enabled, self._app_id = bool(enabled), app_id
            if changed:
                self._drop_flag = True
        if self._enabled and self._thread is None:
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()
        self._wake.set()

    def set_presence(self, **kw):
        self._want = kw or None
        self._wake.set()

    def status(self):
        if Presence is None:
            return "nolib"
        if not self._enabled:
            return "off"
        if not self._app_id:
            return "noid"
        return self._status

    def close(self):
        self._enabled = False
        self._drop_flag = True
        self._wake.set()

    def _drop(self):
        try:
            if self._rpc:
                self._rpc.close()
        except Exception:
            pass
        self._rpc, self._shown, self._drop_flag = None, None, False

    def _loop(self):
        while True:
            try:
                if self._drop_flag or (not self._enabled and self._rpc):
                    self._drop()
                if not self._enabled or not self._app_id or Presence is None:
                    self._status = "off"
                    self._wake.wait(3)
                    self._wake.clear()
                    continue
                if self._rpc is None:
                    self._status = "wait"
                    try:
                        rpc = Presence(self._app_id)
                        rpc.connect()
                        self._rpc, self._shown = rpc, None
                        self._status = "ok"
                    except Exception:
                        self._status = "nodiscord"
                        self._wake.wait(15)
                        self._wake.clear()
                        continue
                if self._want != self._shown:
                    try:
                        if self._want:
                            self._rpc.update(large_image=LARGE_KEY, **self._want)
                        else:
                            self._rpc.clear()
                        self._shown = self._want
                    except Exception:
                        self._status = "nodiscord"
                        self._drop()
                        self._wake.wait(10)
                        self._wake.clear()
                        continue
                self._wake.wait(15)
                self._wake.clear()
            except Exception:
                time.sleep(5)


MSG = {
    "off": ("Показ в Discord выключен", "Discord presence is off"),
    "noid": ("Впиши Application ID", "Enter the Application ID"),
    "nolib": ("Не установлена библиотека pypresence. Запусти Start.bat ещё раз.", "The pypresence library is missing. Run Start.bat again."),
    "wait": ("Подключаюсь к Discord...", "Connecting to Discord..."),
    "ok": ("Подключено: лаунчер виден в Discord", "Connected: the launcher is visible in Discord"),
    "nodiscord": ("Discord не запущен или не принял ID. Открой приложение Discord на ПК и проверь ID.", "Discord is not running or rejected the ID. Open the Discord desktop app and check the ID."),
}


def message(code, lang):
    ru, en = MSG.get(code, MSG["off"])
    return en if lang == "en" else ru
