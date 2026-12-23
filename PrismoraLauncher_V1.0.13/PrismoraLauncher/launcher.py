import json, os, re, sys, shlex, uuid, hashlib, shutil, threading, subprocess, time, webbrowser
import urllib.request, urllib.parse, urllib.error, traceback, inspect, base64, zipfile, zlib, platform
import socket, struct, ssl


def _fix_ssl():
    """macOS: Python с python.org не видит системные сертификаты (CERTIFICATE_VERIFY_FAILED).
    Берём набор сертификатов из certifi, а если его нет, системный файл macOS."""
    ctx = None
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except Exception:
        for cand in ("/etc/ssl/cert.pem", "/private/etc/ssl/cert.pem"):
            if os.path.exists(cand):
                try:
                    ctx = ssl.create_default_context(cafile=cand)
                    break
                except Exception:
                    pass
    if ctx is not None:
        ssl._create_default_https_context = lambda *a, **k: ctx


_fix_ssl()
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import webview
import minecraft_launcher_lib as mll
import banana_id
import playstats
import discord_rpc

APP = "Prismora Launcher"
VERSION = "1.0.13"
IS_MAC = sys.platform == "darwin"
def _resolve_root():
    """Папка данных. Если остались данные от прежнего названия лаунчера, переносим их один раз."""
    env = os.environ.get("PRISMORA_HOME")
    if env:
        return Path(env)
    new = Path.home() / ".prismora"
    old = Path.home() / ("." + "yosoko")
    if not new.exists() and old.exists():
        try:
            old.rename(new)
        except Exception:
            return old
    return new


ROOT = _resolve_root()
ROOT.mkdir(parents=True, exist_ok=True)
CFG_FILE = ROOT / "config.json"
STATS_FILE = ROOT / "stats.json"
REDIRECT = "https://login.live.com/oauth20_desktop.srf"
ICON = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "prismora.ico"
UI = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "ui" / "index.html"
ELY_BASES = ["https://authserver.ely.by/auth", "https://authserver.ely.by/api/authlib-injector/authserver"]
ELY_API = "https://authserver.ely.by/api/authlib-injector"
KIND_DIRS = {"mod": "mods", "resourcepack": "resourcepacks", "shader": "shaderpacks", "world": "saves"}
CF_CLASS = {"mod": 6, "resourcepack": 12, "shader": 6552, "world": 17}
UA = {"User-Agent": "PrismoraLauncher/1.0.13 (personal project)"}

DEFAULT = {
    "account": {"type": "offline", "nick": "Player", "client_id": "", "ms_name": "", "ely_name": ""},
    "settings": {"ram": 4, "res": "854×480", "java": "", "jvm": "-XX:+UseG1GC", "close": False,
                 "console": False, "verify": True, "lang": "Русский", "snaps": False, "theme": "prismora",
                 "upd": True, "update_repo": "", "backup": True, "sort": "name", "fx": True,
                 "discord": True, "discord_id": ""},
    "profiles": [], "selected": "", "servers": [],
}


def ascii_path(p):
    """Путь только из латиницы: на Windows заменяет русские буквы короткими именами 8.3.
    Java на системах, где кодовая страница не русская, не умеет читать такие пути."""
    p = str(p)
    if os.name != "nt":
        return p
    try:
        p.encode("ascii")
        return p
    except UnicodeEncodeError:
        pass
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        n = ctypes.windll.kernel32.GetShortPathNameW(p, buf, 1024)
        if 0 < n < 1024:
            buf.value.encode("ascii")
            return buf.value
    except Exception:
        pass
    return p


def jvm_split(text):
    """Разбор строки JVM-аргументов. На Windows обратные слэши в путях не съедаются."""
    toks = shlex.split(text or "", posix=(os.name != "nt"))
    return [t[1:-1] if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'" else t for t in toks]


def is_inside(path, base):
    """Лежит ли path внутри base. Сравнение по частям пути, а не по началу строки:
    папка abc2 не считается внутри abc."""
    try:
        Path(path).resolve().relative_to(Path(base).resolve())
        return True
    except (ValueError, OSError):
        return False


FRIEND_PREFIX = "PRISMORA1:"


def call_timeout(fn, sec, *a, **k):
    """Вызвать функцию с ограничением по времени, чтобы запуск не зависал на сети."""
    box = {}

    def run():
        try:
            box["r"] = fn(*a, **k)
        except BaseException as e:
            box["e"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(sec)
    if t.is_alive():
        raise TimeoutError("timeout")
    if "e" in box:
        raise box["e"]
    return box.get("r")


def open_path(p):
    """Открыть файл или папку в системной программе: Windows, macOS, Linux."""
    p = str(p)
    if os.name == "nt":
        os.startfile(p)
    elif IS_MAC:
        subprocess.Popen(["open", p])
    else:
        subprocess.Popen(["xdg-open", p])


def default_lang():
    if IS_MAC:
        try:
            out = subprocess.run(["defaults", "read", "-g", "AppleLanguages"], capture_output=True, text=True, timeout=3).stdout
            m = re.search(r'"?([a-zA-Z]{2})[-_"]', out)
            if m:
                return "Русский" if m.group(1).lower() == "ru" else "English"
        except Exception:
            pass
    try:
        import ctypes
        lid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return "Русский" if (lid & 0x3ff) == 0x19 else "English"
    except Exception:
        try:
            import locale
            return "Русский" if (locale.getlocale()[0] or "").lower().startswith(("ru", "russian")) else "English"
        except Exception:
            return "English"


def load_cfg_ex():
    cfg = json.loads(json.dumps(DEFAULT))
    note, data = "", None
    bak = CFG_FILE.with_name("config.json.bak")
    for path in (CFG_FILE, bak):
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            note = "Файл настроек был повреждён, восстановлена резервная копия." if path == bak else note
            break
        except Exception:
            if path == CFG_FILE:
                try:
                    shutil.copy2(path, CFG_FILE.with_name("config.corrupt-%s.json" % time.strftime("%Y%m%d-%H%M%S")))
                except Exception:
                    pass
                note = "Файл настроек был повреждён, резервной копии нет: настройки сброшены."
    if data:
        for k in ("account", "settings"):
            cfg[k].update(data.get(k, {}))
        for k in ("profiles", "selected", "servers", "ms", "ely", "friends", "upd_last"):
            if k in data:
                cfg[k] = data[k]
    if not data and not CFG_FILE.exists() and not bak.exists():
        cfg["settings"]["lang"] = default_lang()
    return cfg, note


def load_cfg():
    return load_cfg_ex()[0]


def safe(name):
    return re.sub(r"[^\w\- ]", "_", name).strip() or "profile"


def offline_uuid(nick):
    return str(uuid.UUID(bytes=hashlib.md5(("OfflinePlayer:" + nick).encode()).digest(), version=3))


MASK = "[СКРЫТО]"


def scrub_text(text, secrets=()):
    for sct in secrets:
        if sct and len(sct) >= 6:
            text = text.replace(sct, MASK)
    text = re.sub(r"(--(?:accessToken|sessionToken|session|uuid|clientToken)\s+)(\S+)", lambda m: m.group(1) + MASK, text)
    text = re.sub(r"(?i)((?:access_?token|client_?token|session(?:_?id)?)[\"']?\s*[:=]\s*[\"']?)[\w\-.+/=]{8,}", lambda m: m.group(1) + MASK, text)
    text = re.sub(r"(?i)(token:)[\w\-.]{16,}", lambda m: m.group(1) + MASK, text)
    text = re.sub(r"eyJ[\w\-]{8,}\.[\w\-]{8,}\.[\w\-]{8,}", MASK, text)
    return text


def analyze_crash(text, rc, ram=None):
    if "UnsupportedClassVersionError" in text:
        m = re.search(r"class file version (\d+)\.\d+.*?up to (\d+)\.\d+", text, re.S)
        d = "Нужна Java %d, а сейчас используется Java %d." % (int(m.group(1)) - 44, int(m.group(2)) - 44) if m else ""
        return ("Неподходящая версия Java (проверьте выбранную версию Java для этой версии Minecraft)", d)
    if "OutOfMemoryError" in text:
        return ("Недостаточно выделенной оперативной памяти (RAM)",
                "Увеличь память в настройках или в «Редактировать» для этой сборки" + (" (сейчас %s ГБ)." % ram if ram else "."))
    if re.search(r"ModResolutionException|Missing or unsupported mandatory dependencies|Could not find required mod|Incompatible mods found|Some of your mods are incompatible|Mod resolution failed", text):
        d = ""
        m = re.search(r"Mod ID: '([^']+)', Requested by: '([^']+)'", text)
        if m:
            d = "Нужен мод «%s» (его требует «%s»)." % (m.group(1), m.group(2))
        else:
            m = re.search(r"Mod '([^']+)' \(([^)]+)\)[^\n]*?requires[^\n]*", text)
            if m:
                d = m.group(0)[:200]
            else:
                m = re.search(r"Could not find required mod:?\s*([^\n]+)", text)
                if m:
                    d = "Не найден мод: " + m.group(1).strip()[:120]
        return ("Не хватает обязательной библиотеки или конфликт модов", d)
    if re.search(r"MixinApplyError|MixinTransformerError|InvalidMixinException|Mixin apply failed", text):
        d = ""
        m = re.search(r"([\w\-.]+)\.mixins?\.json", text) or re.search(r"from mod ([\w\-.]+)", text)
        if m:
            d = "Вероятный мод: " + m.group(1)
        return ("Ошибка совместимости модов (Mixin)", d)
    if re.search(r"EXCEPTION_ACCESS_VIOLATION|Pixel format not accelerated|GLFW error", text):
        return ("Сбой графического драйвера или OpenGL", "Обнови драйвер видеокарты и запусти игру снова.")
    return ("Неизвестная ошибка (код выхода: %s). Подробности в логе ниже" % rc, "")


def total_ram_gb():
    try:
        if IS_MAC:
            return int(round(int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=3).stdout.strip()) / 1024 ** 3))
        if sys.platform.startswith("linux"):
            for ln in open("/proc/meminfo", encoding="utf-8"):
                if ln.startswith("MemTotal:"):
                    return int(round(int(ln.split()[1]) / 1024 ** 2))
        import ctypes

        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MS()
        m.dwLength = ctypes.sizeof(MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return int(round(m.ullTotalPhys / 1024 ** 3))
    except Exception:
        return 0


KR_SERVICE = "PrismoraLauncher"
KR_LEGACY = "Yoso" + "koLauncher"  # прежнее имя хранилища паролей, нужно только для переноса


def _kr():
    try:
        import keyring
        if os.name == "nt":
            from keyring.backends.Windows import WinVaultKeyring
            keyring.set_keyring(WinVaultKeyring())
        return keyring
    except Exception:
        return None


def kr_put(name, text):
    k = _kr()
    if not k:
        return False
    try:
        try:
            old = int(k.get_password(KR_SERVICE, name + "#n") or 0)
        except Exception:
            old = 0
        for i in range(old):
            try:
                k.delete_password(KR_SERVICE, "%s#%d" % (name, i))
            except Exception:
                pass
        parts = [text[i:i + 900] for i in range(0, len(text), 900)] or [""]
        for i, p in enumerate(parts):
            k.set_password(KR_SERVICE, "%s#%d" % (name, i), p)
        k.set_password(KR_SERVICE, name + "#n", str(len(parts)))
        return True
    except Exception as e:
        log_err(e)
        return False


def kr_get(name):
    k = _kr()
    if not k:
        return None
    try:
        n = int(k.get_password(KR_SERVICE, name + "#n") or 0)
        if n <= 0:
            try:  # перенос паролей из прежнего хранилища
                n0 = int(k.get_password(KR_LEGACY, name + "#n") or 0)
                if n0 > 0:
                    text = "".join(k.get_password(KR_LEGACY, "%s#%d" % (name, i)) or "" for i in range(n0))
                    kr_put(name, text)
                    for i in range(n0):
                        try:
                            k.delete_password(KR_LEGACY, "%s#%d" % (name, i))
                        except Exception:
                            pass
                    try:
                        k.delete_password(KR_LEGACY, name + "#n")
                    except Exception:
                        pass
                    return text
            except Exception:
                pass
            return None
        return "".join(k.get_password(KR_SERVICE, "%s#%d" % (name, i)) or "" for i in range(n))
    except Exception:
        return None


def kr_del(name):
    k = _kr()
    if not k:
        return
    try:
        n = int(k.get_password(KR_SERVICE, name + "#n") or 0)
    except Exception:
        n = 0
    for key in [name + "#n"] + ["%s#%d" % (name, i) for i in range(n)]:
        try:
            k.delete_password(KR_SERVICE, key)
        except Exception:
            pass


class ElyError(Exception):
    pass


TR = dict(zip("абвгдежзийклмнопрстуфхцыэ", ["a", "b", "v", "g", "d", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t", "u", "f", "h", "c", "y", "e"]))
TR.update({"ё": "e", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "", "ь": "", "ю": "yu", "я": "ya"})
AUTHLIB = {"url": "https://github.com/yushijinhun/authlib-injector/releases/download/v1.2.8/authlib-injector-1.2.8.jar",
           "sha256": "9c7f4343e6c82034958ffb48c14a2cb0c85928be7283103ce17da00c6d5a7b10"}


def slug(name):
    out = "".join(TR.get(c.lower(), c) for c in name)
    out = re.sub(r"[^A-Za-z0-9._-]+", "-", out).strip("-._")
    return (out or "profile")[:40].lower()


def atomic_write(path, text):
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def file_hash(path, algo="sha1"):
    h = hashlib.new(algo)
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url, dest, sha1=None, sha256=None, sha512=None, headers=None, timeout=60, tries=3):
    """Качает во временный файл, проверяет контрольную сумму и только потом ставит на место."""
    dest = Path(dest)
    part = dest.with_name(dest.name + ".part")
    last = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers=dict(UA, **(headers or {})))
            hs = {a: hashlib.new(a) for a, v in (("sha1", sha1), ("sha256", sha256), ("sha512", sha512)) if v}
            with urllib.request.urlopen(req, timeout=timeout) as r, open(part, "wb") as out:
                while True:
                    chunk = r.read(1 << 16)
                    if not chunk:
                        break
                    out.write(chunk)
                    for h in hs.values():
                        h.update(chunk)
            for a, want in (("sha1", sha1), ("sha256", sha256), ("sha512", sha512)):
                if want and hs[a].hexdigest().lower() != want.lower():
                    raise ValueError("Контрольная сумма файла не совпала (повреждён при скачивании)")
            os.replace(part, dest)
            return dest
        except urllib.error.HTTPError as e:
            last = e
            if e.code < 500 and e.code != 429:
                break
        except Exception as e:
            last = e
        time.sleep(1.2 * (attempt + 1))
    try:
        part.unlink()
    except Exception:
        pass
    raise last or Exception("Не удалось скачать файл")


def single_instance():
    if os.name != "nt":
        try:
            import fcntl
            fh = open(ROOT / "launcher.lock", "w")
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            globals()["_LOCK"] = fh
        except BlockingIOError:
            return False
        except Exception:
            pass
        return True
    try:
        import ctypes
        h = ctypes.windll.kernel32.CreateMutexW(None, False, "PrismoraLauncherSingleInstance")
        if ctypes.windll.kernel32.GetLastError() == 183:
            ctypes.windll.user32.MessageBoxW(0, "Prismora Launcher уже запущен.", "Prismora Launcher", 0x40)
            return False
        globals()["_MUTEX"] = h
    except Exception:
        pass
    return True


def mhash(m):
    return hashlib.sha1(json.dumps(m, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


PACK_HOSTS = {"cdn.modrinth.com", "github.com", "raw.githubusercontent.com", "gitlab.com"}
CF_LOADERS = {"fabric": 4, "forge": 1, "neoforge": 6}
EXPORT_SKIP_DIRS = {"saves", "logs", "crash-reports", "screenshots", ".mixin.out", "CustomSkinLoader", "webcache", "webcache2", "mods", "resourcepacks", "shaderpacks"}
EXPORT_SKIP_FILES = {"game.log", ".prismora_sync.json", "launcher_profiles.json", "usercache.json", "usernamecache.json", "realms_persistence.json"}


def pack_url_ok(url):
    try:
        u = urllib.parse.urlparse(url)
        return u.scheme == "https" and (u.hostname or "").lower() in PACK_HOSTS
    except Exception:
        return False


def pick_runtime(mc):
    try:
        info = mll.runtime.get_version_runtime_information(mc, str(ROOT))
    except Exception:
        info = None
    return info["name"] if info else "jre-legacy"


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:4])


def neo_prefix(mc):
    p = mc.split(".")
    return "%s.%s." % (p[1], p[2] if len(p) > 2 else "0") if len(p) > 1 else ""


def mod_meta(path):
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            if "fabric.mod.json" in names:
                j = json.loads(z.read("fabric.mod.json").decode("utf-8", "ignore"))
                return (j.get("name") or j.get("id")), str(j.get("version", ""))
            for n in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml"):
                if n in names:
                    t = z.read(n).decode("utf-8", "ignore")
                    nm = re.search(r'displayName\s*=\s*"([^"]+)"', t)
                    vr = re.search(r'^\s*version\s*=\s*"([^"]+)"', t, re.M)
                    return (nm.group(1) if nm else None), (vr.group(1) if vr and "$" not in vr.group(1) else "")
    except Exception:
        pass
    return None, ""


def strip_mc(text):
    return re.sub("§.", "", text or "")


def _varint(n):
    out = b""
    while True:
        b = n & 0x7F
        n >>= 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out


def _read_varint(sock):
    res = 0
    for i in range(5):
        b = sock.recv(1)
        if not b:
            raise EOFError
        res |= (b[0] & 0x7F) << (7 * i)
        if not b[0] & 0x80:
            return res
    raise ValueError("varint")


def _motd(d):
    if isinstance(d, str):
        return d
    if isinstance(d, dict):
        return (d.get("text") or "") + "".join(_motd(x) for x in d.get("extra", []))
    if isinstance(d, list):
        return "".join(_motd(x) for x in d)
    return ""


def mc_ping(addr, timeout=3):
    host, _, port = addr.strip().partition(":")
    port = int(port or 25565)
    with socket.create_connection((host, port), timeout=timeout) as sk:
        sk.settimeout(timeout)
        hb = host.encode()
        pkt = b"\x00" + _varint(765) + _varint(len(hb)) + hb + struct.pack(">H", port) + _varint(1)
        sk.sendall(_varint(len(pkt)) + pkt + b"\x01\x00")
        _read_varint(sk)
        _read_varint(sk)
        n = _read_varint(sk)
        data = b""
        while len(data) < n:
            ch = sk.recv(n - len(data))
            if not ch:
                break
            data += ch
        j = json.loads(data.decode("utf-8", "ignore"))
        ms = None
        try:
            t0 = time.time()
            sk.sendall(_varint(9) + b"\x01" + struct.pack(">q", int(t0 * 1000)))
            _read_varint(sk)
            _read_varint(sk)
            sk.recv(8)
            ms = int((time.time() - t0) * 1000)
        except Exception:
            pass
    pl = j.get("players") or {}
    return {"online": True, "players": "%s/%s" % (pl.get("online", "?"), pl.get("max", "?")),
            "version": strip_mc((j.get("version") or {}).get("name", "")), "motd": strip_mc(_motd(j.get("description")).strip())[:120], "ms": ms}


def kw(fn, **k):
    try:
        ok = set(inspect.signature(fn).parameters)
        return {a: b for a, b in k.items() if a in ok}
    except Exception:
        return k


def log_err(e):
    try:
        with open(ROOT / "launcher.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\n" + traceback.format_exc() + "\n")
    except Exception:
        pass


def http_post_json(url, payload, headers=None):
    h = dict(UA)
    h["Content-Type"] = "application/json"
    h.update(headers or {})
    last = None
    for i in range(3):
        try:
            req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=h, method="POST")
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429:
                raise
            last = e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
        time.sleep(1.2 * (i + 1))
    raise last


def sha1_of(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def http_json(url, headers=None):
    h = dict(UA)
    h.update(headers or {})
    last = None
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=25) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429:
                raise
            last = e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
        time.sleep(1.2 * (i + 1))
    raise last


class Api:
    def __init__(self):
        self._cfg, self._notice = load_cfg_ex()
        self._cfg.setdefault("friends", {})
        self._kr_cache = {}
        self._secure = True
        self._load_secrets()
        self._ensure_dirs()
        self._write()
        self._win = None
        self._busy = False
        self._ms = None
        self._last = 0
        self._pending = {}
        self._proc = None
        self._logbuf = []
        self._secrets = []
        self._killed = False
        self._cause = ""
        self._snap = None
        self._playing = None
        self._play_start = 0
        self._t0 = int(time.time())
        self._rpc = discord_rpc.Discord()
        self._rpc_refresh()

    # ---- Discord Rich Presence
    def _lang(self):
        return "en" if self._cfg["settings"].get("lang") == "English" else "ru"

    def _rpc_refresh(self):
        try:
            st = self._cfg["settings"]
            self._rpc.configure(st.get("discord", True), st.get("discord_id", ""))
            if self._playing:
                self._presence_play(self._playing)
            else:
                self._presence_idle()
        except Exception as e:
            log_err(e)

    def _presence_idle(self):
        self._playing = None
        en = self._lang() == "en"
        self._rpc.set_presence(details="In the launcher" if en else "В лаунчере", state="%s %s" % (APP, VERSION),
                               start=self._t0, large_text=APP)

    def _presence_play(self, prof):
        try:
            self._playing = prof
            en = self._lang() == "en"
            md = self._gamedir(prof["name"]) / "mods"
            n = len(list(md.glob("*.jar"))) if md.exists() and prof.get("loader") != "Vanilla" else 0
            state = "Minecraft %s · %s" % (prof.get("version", ""), prof.get("loader", ""))
            if n:
                state += (" · %d mods" if en else " · модов: %d") % n
            self._rpc.set_presence(details=("Playing: " if en else "Играет: ") + prof["name"][:60], state=state[:120],
                                   start=self._play_start, large_text=APP)
        except Exception as e:
            log_err(e)

    def discord_test(self):
        self._rpc_refresh()
        for _ in range(16):
            if self._rpc.status() not in ("wait",):
                break
            time.sleep(0.25)
        time.sleep(0.3)
        code = self._rpc.status()
        return {"ok": code == "ok", "msg": discord_rpc.message(code, self._lang())}

    # ---- статистика
    def _snap_mods(self, prof):
        try:
            names = []
            if prof.get("loader") != "Vanilla":
                for m in banana_id.read_mods(self._gamedir(prof["name"]) / "mods"):
                    if not m["broken"]:
                        names.append(m["name"] or m["file"])
            self._snap = (prof["name"], names)
        except Exception as e:
            log_err(e)

    def _stats_record(self, prof, started):
        try:
            names = self._snap[1] if self._snap and self._snap[0] == prof["name"] else []
            playstats.add_session(STATS_FILE, prof["name"], prof.get("version", ""), prof.get("loader", ""),
                                  started, time.time() - started, names)
        except Exception as e:
            log_err(e)

    def stats_get(self):
        try:
            r = playstats.summary(STATS_FILE, self._cfg["profiles"])
            r["ok"] = True
            return r
        except Exception as e:
            log_err(e)
            return {"ok": False, "msg": str(e)[:120], "profiles": [], "days": [], "recent": [], "total": 0, "sessions": 0}

    # ---- helpers (names with _ are not exposed to JS)
    def _js(self, code):
        try:
            self._win.evaluate_js(code)
        except Exception:
            pass

    def _stash(self, name, text):
        if self._kr_cache.get(name) == text:
            return True
        if kr_put(name, text):
            self._kr_cache[name] = text
            return True
        return False

    def _load_secrets(self):
        c = self._cfg
        try:
            raw = kr_get("microsoft")
            if raw and c.get("ms") is not None:
                c["ms"]["refresh_token"] = json.loads(raw)["refresh_token"]
                self._kr_cache["microsoft"] = raw
            raw = kr_get("ely")
            if raw and c.get("ely") is not None:
                c["ely"].update(json.loads(raw))
                self._kr_cache["ely"] = raw
            raw = kr_get("curseforge")
            if raw:
                c["settings"]["cf_key"] = raw
                self._kr_cache["curseforge"] = raw
        except Exception as e:
            log_err(e)

    def _write(self):
        data = json.loads(json.dumps(self._cfg))
        secure = True
        ms = data.get("ms")
        if ms and ms.get("refresh_token"):
            if self._stash("microsoft", json.dumps({"refresh_token": ms["refresh_token"]})):
                data["ms"] = {k: v for k, v in ms.items() if k not in ("access_token", "refresh_token")}
            else:
                secure = False
        ely = data.get("ely")
        if ely and (ely.get("accessToken") or ely.get("clientToken")):
            if self._stash("ely", json.dumps({"accessToken": ely.get("accessToken"), "clientToken": ely.get("clientToken")})):
                data["ely"] = {k: v for k, v in ely.items() if k not in ("accessToken", "clientToken")}
            else:
                secure = False
        cf = (data.get("settings") or {}).get("cf_key") or ""
        if cf:
            if self._stash("curseforge", cf):
                data["settings"]["cf_key"] = ""
            else:
                secure = False
        elif "curseforge" in self._kr_cache:
            kr_del("curseforge")
            self._kr_cache.pop("curseforge", None)
        self._secure = secure and _kr() is not None
        try:
            if CFG_FILE.exists():
                json.loads(CFG_FILE.read_text(encoding="utf-8"))
                shutil.copy2(CFG_FILE, CFG_FILE.with_name("config.json.bak"))
        except Exception:
            pass
        atomic_write(CFG_FILE, json.dumps(data, ensure_ascii=False, indent=2))

    def _public(self):
        c = json.loads(json.dumps(self._cfg))
        c.pop("ms", None)
        c.pop("ely", None)
        c["secure"] = bool(self._secure)
        c["notice"] = self._notice
        c["friends"] = self._friends()
        return c

    def _versions(self, snaps):
        try:
            types = ("release", "snapshot", "old_beta", "old_alpha") if snaps else ("release",)
            return [v["id"] for v in mll.utils.get_version_list() if v["type"] in types][:600]
        except Exception:
            return []

    def _local_fabric(self, mc):
        best = None
        try:
            for d in (ROOT / "versions").iterdir():
                m = re.fullmatch(r"fabric-loader-(.+)-" + re.escape(mc), d.name)
                if m and (d / (d.name + ".json")).exists() and (best is None or vtuple(m.group(1)) > vtuple(best)):
                    best = m.group(1)
        except Exception:
            pass
        return best

    def _local_forge(self, mc):
        try:
            for d in (ROOT / "versions").iterdir():
                m = re.fullmatch(re.escape(mc) + r"-forge-(.+)", d.name)
                if m and (d / ".prismora_ok").exists():
                    return "%s-%s" % (mc, m.group(1))
        except Exception:
            pass
        return None

    def _install_loader(self, prof, mc, loader, exe, cb, status):
        lv = prof.get("loader_ver")
        if loader == "Fabric":
            status("Ставлю Fabric...")
            if not lv:
                try:
                    lv = call_timeout(mll.fabric.get_latest_loader_version, 12)
                except Exception as e:
                    log_err(e)
                    lv = self._local_fabric(mc)
            if not lv:
                raise Exception("Нет связи с серверами Fabric. Проверь интернет или VPN и запусти снова.")
            vid = "fabric-loader-%s-%s" % (lv, mc)
            if (ROOT / "versions" / vid / (vid + ".json")).exists():
                return vid  # уже установлен: сеть не нужна
            try:
                call_timeout(mll.fabric.install_fabric, 300, mc, str(ROOT), **kw(mll.fabric.install_fabric, loader_version=lv, callback=cb, java=exe))
            except TimeoutError:
                raise Exception("Установка Fabric зависла: нет связи с серверами Fabric или Mojang. Проверь интернет или VPN и запусти снова.")
            return vid
        if loader == "Forge":
            if lv:
                fv = "%s-%s" % (mc, lv) if not str(lv).startswith(mc) else str(lv)
            else:
                try:
                    fv = call_timeout(mll.forge.find_forge_version, 12, mc)
                except Exception as e:
                    log_err(e)
                    fv = self._local_forge(mc)
                    if not fv:
                        raise Exception("Нет связи с серверами Forge. Проверь интернет или VPN и запусти снова.")
            if not fv:
                raise Exception("Для этой версии нет Forge")
            vid = mll.forge.forge_to_installed_version(fv)
            ok = ROOT / "versions" / vid / ".prismora_ok"
            if ok.exists():
                return vid
            status("Ставлю Forge...")
            try:
                call_timeout(mll.forge.install_forge_version, 900, fv, str(ROOT), **kw(mll.forge.install_forge_version, callback=cb, java=exe))
            except TimeoutError:
                raise Exception("Установка Forge зависла: нет связи с серверами. Проверь интернет или VPN и запусти снова.")
            try:
                ok.parent.mkdir(parents=True, exist_ok=True)
                ok.write_text("1")
            except Exception:
                pass
            return vid
        if loader == "NeoForge":
            nf = mll.mod_loader.get_mod_loader("neoforge")
            if not nf.is_minecraft_version_supported(mc):
                raise Exception("NeoForge недоступен для этой версии игры (нужна 1.20.2 или новее)")
            status("Ставлю NeoForge...")
            try:
                return call_timeout(nf.install, 900, mc, str(ROOT), loader_version=lv or None, callback=cb, java=exe)
            except TimeoutError:
                raise Exception("Установка NeoForge зависла: нет связи с серверами. Проверь интернет или VPN и запусти снова.")
        return mc

    def _profile(self, name):
        return next((p for p in self._cfg["profiles"] if p["name"] == name), None)

    def _ensure_dirs(self):
        used = {p.get("dir") for p in self._cfg["profiles"] if p.get("dir")}
        for p in self._cfg["profiles"]:
            if p.get("dir"):
                continue
            legacy = safe(p["name"])
            if (ROOT / "profiles" / legacy).exists() and legacy not in used:
                p["dir"] = legacy
            else:
                base, d, i = slug(p["name"]), slug(p["name"]), 2
                while d in used or (ROOT / "profiles" / d).exists():
                    d = "%s-%d" % (base, i)
                    i += 1
                p["dir"] = d
            used.add(p["dir"])

    def _gamedir(self, name):
        p = self._profile(name)
        d = ROOT / "profiles" / ((p or {}).get("dir") or safe(name))
        d.mkdir(parents=True, exist_ok=True)
        return d

    # ---- API for JS
    def init(self):
        return {"cfg": self._public(), "versions": self._versions(self._cfg["settings"].get("snaps", False)), "root": str(ROOT), "sys": {"ram_gb": total_ram_gb()}}

    def save(self, cfg):
        for k in ("account", "settings", "profiles", "selected", "servers"):
            if k in cfg:
                if k == "profiles":
                    for p in cfg[k]:
                        old = self._profile(p.get("name"))
                        if old:
                            for f in ("last", "play"):
                                if old.get(f, 0) > p.get(f, 0):
                                    p[f] = old[f]
                self._cfg[k] = cfg[k]
                if k == "profiles":
                    names = {p.get("name") for p in cfg[k]}
                    for n in list(self._pending):
                        if n in names:
                            self._pending.pop(n)
                        elif self._pending[n] not in self._cfg["profiles"]:
                            self._cfg["profiles"].append(self._pending[n])
        self._ensure_dirs()
        self._write()
        self._rpc_refresh()
        return True

    def versions(self, snaps):
        return self._versions(bool(snaps))

    def open_folder(self, name):
        try:
            gd = self._gamedir(name)
            for sub in ("mods", "config", "resourcepacks", "shaderpacks", "saves", "screenshots"):
                (gd / sub).mkdir(exist_ok=True)
            open_path(str(gd))
        except Exception:
            pass

    # ---- game process, logs, crash handling
    def _running(self):
        return bool(self._proc and self._proc.poll() is None)

    def kill(self):
        p = self._proc
        if p and p.poll() is None:
            self._killed = True
            try:
                p.terminate()
                p.wait(timeout=5)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
            return {"ok": True}
        return {"ok": False}

    def _pump(self, proc, prof, gdir, started, ram):
        buf, last = [], time.time()

        def flush():
            nonlocal buf, last
            if buf:
                self._js("onLog(%s)" % json.dumps(buf))
                buf = []
            last = time.time()

        try:
            for raw in proc.stdout:
                line = scrub_text(raw.rstrip("\r\n"), self._secrets)
                self._logbuf.append(line)
                if len(self._logbuf) > 8000:
                    del self._logbuf[:1000]
                buf.append(line)
                if len(buf) >= 60 or time.time() - last > 0.2:
                    flush()
        except Exception as e:
            log_err(e)
        flush()
        rc = proc.wait()
        prof["last"] = int(started)
        prof["play"] = int(prof.get("play", 0)) + int(time.time() - started)
        try:
            self._write()
        except Exception:
            pass
        self._stats_record(prof, started)
        self._presence_idle()
        self._js("onStats(%s,%d,%d)" % (json.dumps(prof["name"]), prof["last"], prof["play"]))
        self._js("onGameState(false)")
        if self._killed:
            self._js("onStatus('Игра остановлена')")
            return
        if rc != 0:
            self._handle_crash(prof, gdir, started, rc, ram)

    def _read_tail(self, path, n=400000):
        try:
            return Path(path).read_text(encoding="utf-8", errors="replace")[-n:]
        except Exception:
            return ""

    def _newest_crash(self, gdir, since=0):
        try:
            files = [f for f in (gdir / "crash-reports").glob("crash-*.txt") if f.stat().st_mtime >= since]
            if files:
                return self._read_tail(max(files, key=lambda f: f.stat().st_mtime), 300000)
        except Exception:
            pass
        return ""

    def _handle_crash(self, prof, gdir, started, rc, ram):
        crash = self._newest_crash(gdir, started - 2)
        latest = self._read_tail(gdir / "logs" / "latest.log")
        full = "\n".join([crash, latest, "\n".join(self._logbuf)])
        cause, detail = analyze_crash(full, rc, ram)
        self._cause = cause + (" " + detail if detail else "")
        self._js("onCrash(%s)" % json.dumps({"rc": rc, "cause": cause, "detail": detail, "has_crash": bool(crash)}))

    def log_get(self, kind, name):
        try:
            gdir = self._gamedir(name)
            if kind == "latest":
                text = self._read_tail(gdir / "logs" / "latest.log")
            elif kind == "crash":
                text = self._newest_crash(gdir)
            else:
                text = "\n".join(self._logbuf)
                if self._cause:
                    text = "=== Возможная причина вылета: %s ===\n\n%s" % (self._cause, text)
            return {"ok": True, "text": scrub_text(text, self._secrets)}
        except Exception as e:
            return {"ok": False, "text": "", "msg": str(e)}

    def _save_text(self, text, fname):
        path, failed = None, False
        try:
            dlg = getattr(webview, "FileDialog", None)
            typ = dlg.SAVE if dlg else webview.SAVE_DIALOG
            res = self._win.create_file_dialog(typ, save_filename=fname)
            if res:
                path = res if isinstance(res, str) else res[0]
            else:
                return {"ok": False, "msg": "Сохранение отменено"}
        except Exception:
            failed = True
        try:
            if failed or not path:
                d = ROOT / "logs"
                d.mkdir(exist_ok=True)
                path = str(d / fname)
            Path(path).write_text(text, encoding="utf-8")
            return {"ok": True, "msg": "Сохранено: " + str(path)}
        except Exception as e:
            return {"ok": False, "msg": "Не удалось сохранить: " + str(e)[:80]}

    def log_save(self, kind, name):
        return self._save_text(self.log_get(kind, name)["text"], "prismora-%s-%s.txt" % (kind, time.strftime("%Y%m%d-%H%M%S")))

    def _mod_warnings(self, prof):
        out, ids = [], {}
        mdir = self._gamedir(prof["name"]) / "mods"
        loader = prof["loader"]
        if not mdir.exists():
            return out
        for f in sorted(mdir.glob("*.jar")):
            try:
                with zipfile.ZipFile(f) as z:
                    names = set(z.namelist())
                    mid = None
                    if "fabric.mod.json" in names:
                        try:
                            mid = json.loads(z.read("fabric.mod.json").decode("utf-8", "ignore")).get("id")
                        except Exception:
                            pass
                    elif "META-INF/mods.toml" in names:
                        mm = re.search(r'modId\s*=\s*"([^"]+)"', z.read("META-INF/mods.toml").decode("utf-8", "ignore"))
                        mid = mm.group(1) if mm else None
            except Exception:
                out.append("%s: файл повреждён или не является модом" % f.name)
                continue
            fab = "fabric.mod.json" in names or "quilt.mod.json" in names
            frg = "META-INF/mods.toml" in names or "META-INF/neoforge.mods.toml" in names or "mcmod.info" in names
            if loader == "Vanilla" and (fab or frg):
                out.append("%s: в сборке Vanilla моды не загрузятся" % f.name)
            elif loader == "Fabric" and frg and not fab:
                out.append("%s: мод для Forge, а сборка на Fabric" % f.name)
            elif loader == "Forge" and fab and not frg:
                out.append("%s: мод для Fabric, а сборка на Forge" % f.name)
            elif loader == "NeoForge" and fab and not frg:
                out.append("%s: мод для Fabric, а сборка на NeoForge" % f.name)
            if mid:
                if mid in ids:
                    out.append("Два файла одного мода (%s): %s и %s" % (mid, ids[mid], f.name))
                ids[mid] = f.name
        for p in mdir.glob("*.part"):
            out.append("%s: недокачанный файл, удали его" % p.name)
        return out

    def _diag_text(self, name):
        p = self._profile(name) or {}
        c = self._cfg
        L = ["Prismora Launcher " + VERSION, time.strftime("%Y-%m-%d %H:%M:%S"),
             "Система: %s | Python %s | ОЗУ: %s ГБ" % (platform.platform(), platform.python_version(), total_ram_gb() or "?"),
             "Аккаунт: %s" % c["account"]["type"],
             "Сборка: %s | %s | %s | память: %s" % (p.get("name"), p.get("version"), p.get("loader"), p.get("ram") or c["settings"].get("ram")),
             "Настройки: окно %s | JVM %s | Java: %s" % (c["settings"].get("res"), c["settings"].get("jvm"), c["settings"].get("java") or "авто"),
             "Сборок: %d | друзей: %d" % (len(c["profiles"]), len(c.get("friends", {})))]
        try:
            md = self._gamedir(name) / "mods"
            mods = sorted(x.name for x in md.glob("*.jar")) if md.exists() else []
            L.append("Моды (%d): %s" % (len(mods), ", ".join(mods[:80])))
            L += ["Предупреждения: " + w for w in self._mod_warnings(p)] if p else []
        except Exception:
            pass
        L.append("\n--- launcher.log (хвост) ---\n" + self._read_tail(ROOT / "launcher.log", 6000))
        L.append("\n--- консоль игры (последние строки) ---\n" + "\n".join(self._logbuf[-300:]))
        try:
            gd = self._gamedir(name)
            L.append("\n--- latest.log (хвост) ---\n" + self._read_tail(gd / "logs" / "latest.log", 20000))
            L.append("\n--- отчёт о вылете ---\n" + self._newest_crash(gd)[:20000])
        except Exception:
            pass
        return scrub_text("\n".join(L), self._secrets)

    def diag_get(self, name):
        return {"ok": True, "text": self._diag_text(name)}

    def diag_save(self, name):
        return self._save_text(self._diag_text(name), "prismora-diagnostics-%s.txt" % time.strftime("%Y%m%d-%H%M%S"))

    def profile_rename(self, old, new):
        new = (new or "").strip()
        p = self._profile(old)
        if not p or not new:
            return {"ok": False, "msg": "Некорректное имя"}
        if new != old and self._profile(new):
            return {"ok": False, "msg": "Сборка с таким именем уже есть"}
        self._ensure_dirs()
        p["name"] = new
        if self._cfg.get("selected") == old:
            self._cfg["selected"] = new
        self._write()
        if new != old:
            try:
                playstats.rename_profile(STATS_FILE, old, new)
            except Exception:
                pass
        return {"ok": True}

    def profile_delete(self, name, files):
        p = self._profile(name)
        if not p:
            return {"ok": False}
        self._ensure_dirs()
        self._cfg["profiles"].remove(p)
        if self._cfg.get("selected") == name:
            self._cfg["selected"] = self._cfg["profiles"][0]["name"] if self._cfg["profiles"] else ""
        if files:
            d = ROOT / "profiles" / (p.get("dir") or safe(name))
            base = (ROOT / "profiles").resolve()
            if d.exists() and is_inside(d, base):
                shutil.rmtree(d, ignore_errors=True)
        self._write()
        return {"ok": True}

    def open_log(self, name):
        p = self._gamedir(name) / "game.log"
        if not p.exists():
            p = ROOT / "launcher.log"
        try:
            if not p.exists():
                p.write_text("Лог пока пуст.", encoding="utf-8")
            open_path(str(p))
        except Exception:
            pass

    # ---- skins
    def _ms_token(self):
        c = self._cfg
        ms = mll.microsoft_account.complete_refresh(c["account"]["client_id"], None, REDIRECT, c["ms"]["refresh_token"])
        c["ms"] = ms
        self._write()
        return ms["access_token"]

    def _upload_skin_ms(self, slim):
        boundary = "----prismora" + uuid.uuid4().hex
        png = (ROOT / "skin.png").read_bytes()
        body = b"".join([
            ('--%s\r\nContent-Disposition: form-data; name="variant"\r\n\r\n%s\r\n' % (boundary, "slim" if slim else "classic")).encode(),
            ('--%s\r\nContent-Disposition: form-data; name="file"; filename="skin.png"\r\nContent-Type: image/png\r\n\r\n' % boundary).encode(),
            png, ("\r\n--%s--\r\n" % boundary).encode()])
        h = dict(UA)
        h.update({"Authorization": "Bearer " + self._ms_token(), "Content-Type": "multipart/form-data; boundary=" + boundary})
        urllib.request.urlopen(urllib.request.Request("https://api.minecraftservices.com/minecraft/profile/skins", data=body, method="POST", headers=h), timeout=40)

    def set_skin(self, data_url, slim):
        try:
            if data_url:
                (ROOT / "skin.png").write_bytes(base64.b64decode(data_url.split(",", 1)[1]))
            elif not (ROOT / "skin.png").exists():
                return {"ok": True, "msg": ""}
            self._cfg["account"]["slim"] = bool(slim)
            self._write()
            if self._cfg["account"]["type"] == "microsoft" and self._cfg.get("ms"):
                self._upload_skin_ms(slim)
                return {"ok": True, "msg": "Скин отправлен в твой аккаунт Minecraft, его увидят все"}
            if self._cfg["account"]["type"] == "ely":
                return {"ok": True, "msg": "Скин сохранён здесь. Для Ely.by скин меняется на сайте ely.by"}
            return {"ok": True, "msg": "Скин сохранён. В игре появится при запуске сборки с Fabric или Forge"}
        except Exception as e:
            log_err(e)
            return {"ok": False, "msg": "Не удалось сохранить скин: " + str(e)[:80]}

    def clear_skin(self):
        try:
            (ROOT / "skin.png").unlink()
        except Exception:
            pass
        return {"ok": True}

    def get_skin(self):
        acc = self._cfg["account"]
        if acc["type"] == "ely" and acc.get("ely_name"):
            try:
                t = http_json("https://skinsystem.ely.by/textures/" + urllib.parse.quote(acc["ely_name"]))
                sk = t.get("SKIN")
                if sk:
                    raw = urllib.request.urlopen(urllib.request.Request(sk["url"], headers=UA), timeout=20).read()
                    return {"ok": True, "data": "data:image/png;base64," + base64.b64encode(raw).decode(),
                            "slim": (sk.get("metadata") or {}).get("model") == "slim"}
            except Exception as e:
                log_err(e)
        if acc["type"] == "microsoft" and self._cfg.get("ms"):
            try:
                req = urllib.request.Request("https://api.minecraftservices.com/minecraft/profile",
                                             headers=dict(UA, Authorization="Bearer " + self._ms_token()))
                prof = json.load(urllib.request.urlopen(req, timeout=20))
                sk = next((x for x in prof.get("skins", []) if x.get("state") == "ACTIVE"), None)
                if sk:
                    raw = urllib.request.urlopen(urllib.request.Request(sk["url"], headers=UA), timeout=20).read()
                    return {"ok": True, "data": "data:image/png;base64," + base64.b64encode(raw).decode(), "slim": sk.get("variant") == "SLIM"}
            except Exception as e:
                log_err(e)
        p = ROOT / "skin.png"
        if p.exists():
            return {"ok": True, "data": "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode(), "slim": bool(acc.get("slim"))}
        return {"ok": False}

    def _offline_skin(self, name, gdir, prof, status):
        if prof["loader"] == "Vanilla":
            status("Скин в игре: нужна сборка Fabric или Forge")
            return
        try:
            mdir = gdir / "mods"
            mdir.mkdir(exist_ok=True)
            if not any("customskinloader" in f.name.lower() for f in mdir.glob("*.jar")):
                status("Ставлю CustomSkinLoader...")
                self._install_mod("idMHQ4n2", prof["version"], prof["loader"], mdir, set(), 0)
            dst = gdir / "CustomSkinLoader" / "LocalSkin" / "skins"
            dst.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / "skin.png", dst / (name + ".png"))
        except Exception as e:
            log_err(e)
            status("Скин не применён: " + str(e)[:40])

    # ---- CurseForge
    def _cf_headers(self):
        key = (self._cfg["settings"].get("cf_key") or "").strip().strip('"').strip("'").strip()
        if not key:
            raise Exception("Нужен API-ключ CurseForge: Настройки, блок «Лаунчер»")
        return {"x-api-key": key, "Accept": "application/json"}

    def _cf_get(self, url):
        h = self._cf_headers()
        h["Accept"] = "application/json"
        try:
            return http_json(url, h)
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", "ignore")[:120]
            except Exception:
                pass
            raise Exception("HTTP %s %s" % (e.code, body.strip()))

    def cf_check(self):
        try:
            r = self._cf_get("https://api.curseforge.com/v1/games/432")
            return {"ok": True, "msg": "Ключ работает: " + r["data"]["name"]}
        except Exception as e:
            m = str(e)
            if "403" in m:
                hint = " Ключ не принят. Проверь, что скопировал его целиком (он начинается с $2a$) из console.curseforge.com. Если всё верно, попробуй включить VPN: доступ мог быть закрыт для твоего региона."
            elif "401" in m:
                hint = " Ключ неверный или не активирован."
            else:
                hint = ""
            return {"ok": False, "msg": m[:120] + "." + hint}

    def _cf_err(self, e):
        if isinstance(e, urllib.error.HTTPError):
            if e.code in (401, 403):
                return "CurseForge не принял ключ (ошибка %d). Скопируй ключ целиком с console.curseforge.com (раздел API Keys) и нажми «Проверить ключ» в настройках." % e.code
            return "CurseForge: ошибка %d" % e.code
        return "CurseForge: " + str(e)[:100]

    def cf_search(self, query, version, loader, kind="mod", sort="downloads"):
        if kind == "modpack":
            return {"ok": False, "msg": "Модпаки CurseForge пока не поддерживаются, используй Modrinth."}
        try:
            h = self._cf_headers()
            params = {"gameId": 432, "classId": CF_CLASS.get(kind, 6), "searchFilter": query, "gameVersion": version,
                      "pageSize": 20, "sortField": {"downloads": 2, "newest": 11, "updated": 3}.get(sort, 2), "sortOrder": "desc"}
            lt = CF_LOADERS.get(loader.lower())
            if kind == "mod" and lt:
                params["modLoaderType"] = lt
            data = self._cf_get("https://api.curseforge.com/v1/mods/search?" + urllib.parse.urlencode(params))["data"]
            return {"ok": True, "items": [{"id": str(m["id"]), "title": m["name"], "desc": m.get("summary", ""),
                    "icon": (m.get("logo") or {}).get("thumbnailUrl", ""),
                    "author": (m.get("authors") or [{}])[0].get("name", ""), "downloads": int(m.get("downloadCount", 0)),
                    "url": (m.get("links") or {}).get("websiteUrl", "")} for m in data]}
        except Exception as e:
            return {"ok": False, "msg": self._cf_err(e)}

    def _extract_world(self, zpath, saves):
        with zipfile.ZipFile(zpath) as z:
            infos = [m for m in z.infolist() if not m.filename.startswith("__MACOSX")]
            tops = {m.filename.split("/")[0] for m in infos if m.filename.strip("/")}
            root = saves if len(tops) == 1 else saves / safe(Path(zpath).stem)
            root.mkdir(parents=True, exist_ok=True)
            base = root.resolve()
            for m in infos:
                out = (root / m.filename).resolve()
                if is_inside(out, base):
                    z.extract(m, root)

    def _cf_install(self, mid, version, loader, kind, dest, h, seen, depth):
        if mid in seen:
            return 0
        seen.add(mid)
        q = {"gameVersion": version, "pageSize": 10}
        lt = CF_LOADERS.get(loader.lower(), 0)
        if kind == "mod":
            q["modLoaderType"] = lt
        files = http_json(f"https://api.curseforge.com/v1/mods/{mid}/files?" + urllib.parse.urlencode(q), h)["data"]
        if not files:
            raise Exception("Нет файла под эту версию")
        f = sorted(files, key=lambda x: x["fileDate"], reverse=True)[0]
        if not f.get("downloadUrl"):
            raise PermissionError("restricted")
        sha1 = next((x.get("value") for x in f.get("hashes", []) if x.get("algo") == 1), None)
        target = dest / os.path.basename(f["fileName"])
        download(f["downloadUrl"], target, sha1=sha1, timeout=90)
        if kind == "world":
            self._extract_world(target, dest)
            target.unlink()
        n = 1
        if kind == "mod" and depth < 3:
            for d in f.get("dependencies", []):
                if d.get("relationType") == 3:
                    try:
                        n += self._cf_install(str(d["modId"]), version, loader, kind, dest, h, seen, depth + 1)
                    except Exception:
                        pass
        return n

    def cf_install(self, mid, profile_name, page_url, kind="mod"):
        p = self._profile(profile_name)
        if not p or (kind == "mod" and p["loader"] == "Vanilla"):
            return {"ok": False, "msg": "Для модов нужен профиль с Fabric или Forge"}
        try:
            h = self._cf_headers()
            dest = self._gamedir(p["name"]) / KIND_DIRS.get(kind, "mods")
            dest.mkdir(exist_ok=True)
            n = self._cf_install(mid, p["version"], p["loader"], kind, dest, h, set(), 0)
            hint = " Карта появится в списке миров игры." if kind == "world" else (" Для шейдеров нужен мод Iris." if kind == "shader" else "")
            return {"ok": True, "msg": f"Установлено: {n}." + hint}
        except PermissionError:
            if page_url and str(page_url).startswith("https://"):
                webbrowser.open(page_url)
            return {"ok": False, "msg": "Автор запретил скачивание из лаунчеров. Открыл страницу: скачай файл вручную в нужную папку через «Папка игры»"}
        except Exception as e:
            return {"ok": False, "msg": self._cf_err(e) if isinstance(e, urllib.error.HTTPError) else "Не удалось: " + str(e)[:120]}

    # ---- friends
    def _friends(self):
        out = []
        for n, f in self._cfg.get("friends", {}).items():
            m = f["m"]
            out.append({"name": n, "version": m["mc"], "loader": m["loader"], "mods": len(m.get("mods", [])),
                        "packs": len(m.get("res", [])) + len(m.get("shd", [])), "addr": m.get("addr", ""),
                        "miss": len(m.get("miss", [])), "confirmed": f.get("ok") == mhash(m)})
        return out

    def friend_code(self, profile_name, address):
        p = self._profile(profile_name)
        if not p:
            return {"ok": False, "msg": "Сборка не найдена"}
        try:
            gdir = self._gamedir(p["name"])
            m = {"v": 1, "mc": p["version"], "loader": p["loader"], "addr": (address or "").strip(),
                 "mods": [], "res": [], "shd": [], "miss": []}
            for key, dirname in (("mods", "mods"), ("res", "resourcepacks"), ("shd", "shaderpacks")):
                d = gdir / dirname
                files = [f for f in d.iterdir() if f.is_file() and f.suffix.lower() in (".jar", ".zip")] if d.exists() else []
                if not files:
                    continue
                hs = {sha1_of(f): f for f in files}
                found = http_post_json("https://api.modrinth.com/v2/version_files", {"hashes": list(hs), "algorithm": "sha1"})
                for h, f in hs.items():
                    v = found.get(h)
                    if v:
                        m[key].append([v["project_id"], v["id"], h, f.name])
                    else:
                        m["miss"].append(f.name)
            raw = zlib.compress(json.dumps(m, separators=(",", ":"), ensure_ascii=False).encode("utf-8"), 9)
            code = FRIEND_PREFIX + base64.urlsafe_b64encode(raw).decode()
            msg = "Код готов: модов %d, ресурсов %d." % (len(m["mods"]), len(m["res"]) + len(m["shd"]))
            if m["miss"]:
                msg += " Не найдено на Modrinth: %d (друг не получит их автоматически)." % len(m["miss"])
            return {"ok": True, "code": code, "msg": msg}
        except Exception as e:
            log_err(e)
            return {"ok": False, "msg": "Не удалось: " + str(e)[:100]}

    def friend_add(self, name, code):
        try:
            code = (code or "").strip()
            if not name:
                return {"ok": False, "msg": "Введи имя друга"}
            if not code.startswith(FRIEND_PREFIX):
                return {"ok": False, "msg": "Это не код Prismora"}
            data = zlib.decompressobj().decompress(base64.urlsafe_b64decode(code[len(FRIEND_PREFIX):]), 2000000)
            m = json.loads(data.decode("utf-8"))
            if m.get("v") != 1 or not m.get("mc") or m.get("loader") not in ("Vanilla", "Fabric", "Forge", "NeoForge"):
                raise ValueError("неверный формат")
            prev = self._cfg.setdefault("friends", {}).get(name) or {}
            self._cfg["friends"][name] = {"m": m, "ok": prev.get("ok") if prev.get("ok") == mhash(m) else None}
            self._write()
            return {"ok": True, "msg": "Друг добавлен: " + name, "friends": self._friends()}
        except Exception as e:
            return {"ok": False, "msg": "Код не подошёл: " + str(e)[:80]}

    def friend_remove(self, name):
        self._cfg.get("friends", {}).pop(name, None)
        self._write()
        return {"ok": True, "friends": self._friends()}

    def friend_details(self, name):
        f = self._cfg.get("friends", {}).get(name)
        if not f:
            return {"ok": False}
        m, titles = f["m"], {}
        try:
            ids = sorted({i[0] for k in ("mods", "res", "shd") for i in m.get(k, [])})
            if ids:
                for pr in http_json("https://api.modrinth.com/v2/projects?" + urllib.parse.urlencode({"ids": json.dumps(ids)})):
                    titles[pr["id"]] = pr["title"]
        except Exception:
            pass

        def lst(k):
            return ["%s (%s)" % (titles.get(i[0], i[0]), os.path.basename(str(i[3]))) for i in m.get(k, [])]

        return {"ok": True, "mc": m["mc"], "loader": m["loader"], "addr": m.get("addr", ""), "mods": lst("mods"),
                "res": lst("res"), "shd": lst("shd"), "miss": [os.path.basename(str(x)) for x in m.get("miss", [])],
                "confirmed": f.get("ok") == mhash(m)}

    def friend_confirm(self, name):
        f = self._cfg.get("friends", {}).get(name)
        if not f:
            return {"ok": False}
        f["ok"] = mhash(f["m"])
        self._write()
        return {"ok": True, "friends": self._friends()}

    def _sync_friend(self, prof, status):
        f = self._cfg.get("friends", {}).get(prof.get("friend", ""))
        if not f:
            return
        m = f["m"]
        if f.get("ok") != mhash(m):
            raise Exception("Состав сборки друга не подтверждён. Нажми «Подключиться» и подтверди список модов.")
        gdir = self._gamedir(prof["name"])
        marker = gdir / ".prismora_sync.json"
        try:
            old = json.loads(marker.read_text(encoding="utf-8"))
        except Exception:
            old = []
        keep = []
        for key, dirname in (("mods", "mods"), ("res", "resourcepacks"), ("shd", "shaderpacks")):
            items = m.get(key, [])
            if not items:
                continue
            d = gdir / dirname
            d.mkdir(exist_ok=True)
            hashes = [i[2] for i in items]
            found = http_post_json("https://api.modrinth.com/v2/version_files", {"hashes": hashes, "algorithm": "sha1"})
            for h in hashes:
                v = found.get(h)
                if not v:
                    continue
                fl = next((x for x in v["files"] if (x.get("hashes") or {}).get("sha1") == h), v["files"][0])
                name = os.path.basename(fl["filename"])
                if not name.lower().endswith((".jar", ".zip")):
                    continue
                target = d / name
                keep.append(dirname + "/" + name)
                if target.exists() and file_hash(target) == h:
                    continue
                status("Скачиваю " + name[:30] + "...")
                download(fl["url"], target, sha1=h, timeout=90)
        for rel in old:
            if rel not in keep:
                try:
                    (gdir / rel).unlink()
                except Exception:
                    pass
        atomic_write(marker, json.dumps(keep))

    # ---- modpacks (.mrpack): install, import, export
    def _pick_open(self):
        try:
            dlg = getattr(webview, "FileDialog", None)
            typ = dlg.OPEN if dlg else webview.OPEN_DIALOG
            res = self._win.create_file_dialog(typ, file_types=("Сборки Modrinth (*.mrpack)", "Все файлы (*.*)"))
            return (res if isinstance(res, str) else res[0]) if res else None
        except Exception as e:
            log_err(e)
            return None

    def _ask_save_path(self, fname):
        try:
            dlg = getattr(webview, "FileDialog", None)
            typ = dlg.SAVE if dlg else webview.SAVE_DIALOG
            res = self._win.create_file_dialog(typ, save_filename=fname)
            return (res if isinstance(res, str) else res[0]) if res else None
        except Exception:
            d = ROOT / "exports"
            d.mkdir(exist_ok=True)
            return str(d / fname)

    def _emit(self, frac, text):
        if time.time() - self._last > 0.1 or frac >= 1:
            self._last = time.time()
            self._js("onProgress(%.3f)" % frac)
        if text:
            self._js("onStatus(%s)" % json.dumps(text[:60]))

    def pack_install_modrinth(self, pid, title):
        if self._busy or self._running():
            return {"ok": False, "msg": "Дождись окончания текущей операции"}
        self._busy = True
        threading.Thread(target=self._pack_job, args=("mr", pid, title), daemon=True).start()
        return {"ok": True}

    def pack_import(self):
        if self._busy or self._running():
            return {"ok": False, "msg": "Дождись окончания текущей операции"}
        path = self._pick_open()
        if not path:
            return {"ok": False, "msg": "Импорт отменён"}
        self._busy = True
        threading.Thread(target=self._pack_job, args=("file", path, ""), daemon=True).start()
        return {"ok": True}

    def _pack_job(self, kind, arg, title):
        try:
            if kind == "mr":
                self._emit(0, "Ищу версию сборки...")
                vs = http_json("https://api.modrinth.com/v2/project/%s/version" % arg)
                if not vs:
                    raise Exception("У сборки нет версий")
                v = next((x for x in vs if x.get("version_type") == "release"), vs[0])
                f = next((x for x in v["files"] if x.get("primary")), v["files"][0])
                d = ROOT / "packs"
                d.mkdir(exist_ok=True)
                path = d / os.path.basename(f["filename"])
                self._emit(0, "Скачиваю сборку...")
                hs = f.get("hashes") or {}
                download(f["url"], path, sha1=hs.get("sha1"), sha512=hs.get("sha512"), timeout=120)
                title = title or v.get("name")
            else:
                path = Path(arg)
            prof = self._install_pack(path, title)
            self._js("onPackDone(%s)" % json.dumps({"ok": True, "msg": "Сборка установлена: " + prof["name"], "profile": prof}))
        except Exception as e:
            log_err(e)
            self._js("onPackDone(%s)" % json.dumps({"ok": False, "msg": ("Не удалось: %s" % e)[:200]}))
        finally:
            self._busy = False

    def _install_pack(self, path, title):
        with zipfile.ZipFile(path) as z:
            try:
                idx = json.loads(z.read("modrinth.index.json").decode("utf-8"))
            except KeyError:
                raise Exception("Это не файл .mrpack (нет modrinth.index.json)")
            deps = idx.get("dependencies") or {}
            mc = deps.get("minecraft")
            if idx.get("game") != "minecraft" or not mc:
                raise Exception("В сборке не указана версия Minecraft")
            if "quilt-loader" in deps:
                raise Exception("Сборки на Quilt пока не поддерживаются")
            loader, lv = "Vanilla", None
            for key, nm in (("fabric-loader", "Fabric"), ("forge", "Forge"), ("neoforge", "NeoForge")):
                if key in deps:
                    loader, lv = nm, deps[key]
            base = (title or idx.get("name") or Path(path).stem).strip()[:60] or "Сборка"
            name, i = base, 2
            while self._profile(name):
                name = "%s %d" % (base, i)
                i += 1
            prof = {"name": name, "version": mc, "loader": loader}
            if lv:
                prof["loader_ver"] = lv
            self._cfg["profiles"].append(prof)
            self._ensure_dirs()
            gdir = self._gamedir(name)
            root = gdir.resolve()
            try:
                files = [f for f in idx.get("files", []) if (f.get("env") or {}).get("client") != "unsupported"]
                total, done = len(files) + 1, 0

                def one(f):
                    rel = os.path.normpath(f["path"])
                    dest = (gdir / rel).resolve()
                    if os.path.isabs(rel) or ".." in Path(rel).parts or not is_inside(dest, root):
                        raise Exception("Небезопасный путь в сборке: " + str(f["path"]))
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    hs = f.get("hashes") or {}
                    urls = [u for u in f.get("downloads", []) if pack_url_ok(u)]
                    if not urls:
                        raise Exception("Нет разрешённого адреса скачивания: " + str(f["path"]))
                    last = None
                    for u in urls:
                        try:
                            download(u, dest, sha1=hs.get("sha1"), sha512=hs.get("sha512"), timeout=90)
                            return rel
                        except Exception as e:
                            last = e
                    raise last

                self._emit(0, "Скачиваю файлы сборки...")
                with ThreadPoolExecutor(max_workers=6) as ex:
                    futs = [ex.submit(one, f) for f in files]
                    for fu in as_completed(futs):
                        fu.result()
                        done += 1
                        self._emit(done / total, "Скачано файлов: %d из %d" % (done, len(files)))
                size = 0
                for prefix in ("overrides/", "client-overrides/"):
                    for m in z.infolist():
                        if not m.filename.startswith(prefix) or m.filename.endswith("/"):
                            continue
                        rel = m.filename[len(prefix):]
                        out = (gdir / rel).resolve()
                        size += m.file_size
                        if size > 4 * 1024 ** 3:
                            raise Exception("Сборка слишком большая")
                        if not rel or not is_inside(out, root):
                            raise Exception("Небезопасный путь в сборке: " + m.filename)
                        out.parent.mkdir(parents=True, exist_ok=True)
                        with z.open(m) as src, open(out, "wb") as dst:
                            shutil.copyfileobj(src, dst)
                self._emit(1, "Готово")
            except Exception:
                try:
                    self._cfg["profiles"].remove(prof)
                    shutil.rmtree(gdir, ignore_errors=True)
                except Exception:
                    pass
                raise
        self._pending[name] = prof
        self._write()
        return prof

    def _loader_version(self, p):
        if p.get("loader_ver"):
            return p["loader_ver"]
        mc, loader, vd = p["version"], p["loader"], ROOT / "versions"
        try:
            if loader == "Fabric":
                c = sorted(vd.glob("fabric-loader-*-" + mc), key=lambda x: x.stat().st_mtime)
                if c:
                    return c[-1].name[len("fabric-loader-"):-len("-" + mc)]
                return mll.fabric.get_latest_loader_version()
            if loader == "Forge":
                c = sorted(vd.glob(mc + "-forge-*"), key=lambda x: x.stat().st_mtime)
                if c:
                    return c[-1].name[len(mc + "-forge-"):]
                fv = mll.forge.find_forge_version(mc)
                return fv.split("-", 1)[1] if fv else None
            if loader == "NeoForge":
                pre = neo_prefix(mc)
                c = sorted([x for x in vd.glob("neoforge-*") if x.name[len("neoforge-"):].startswith(pre)], key=lambda x: x.stat().st_mtime)
                if c:
                    return c[-1].name[len("neoforge-"):]
                return mll.mod_loader.get_mod_loader("neoforge").get_latest_loader_version(mc)
        except Exception as e:
            log_err(e)
        return None

    def pack_export(self, name, include_worlds):
        p = self._profile(name)
        if not p:
            return {"ok": False, "msg": "Сборка не найдена"}
        if self._busy or self._running():
            return {"ok": False, "msg": "Дождись окончания текущей операции"}
        path = self._ask_save_path(safe(name) + ".mrpack")
        if not path:
            return {"ok": False, "msg": "Экспорт отменён"}
        self._busy = True
        threading.Thread(target=self._export_job, args=(p, path, bool(include_worlds)), daemon=True).start()
        return {"ok": True}

    def _export_job(self, p, path, include_worlds):
        try:
            gdir = self._gamedir(p["name"])
            deps = {"minecraft": p["version"]}
            lv = self._loader_version(p)
            key = {"Fabric": "fabric-loader", "Forge": "forge", "NeoForge": "neoforge"}.get(p["loader"])
            if key:
                if not lv:
                    raise Exception("Не удалось определить версию загрузчика")
                deps[key] = lv
            index_files, extra, hashed = [], [], {}
            for dname in ("mods", "resourcepacks", "shaderpacks"):
                d = gdir / dname
                if d.exists():
                    for f in sorted(d.iterdir()):
                        if f.is_file():
                            if f.suffix.lower() in (".jar", ".zip"):
                                hashed[file_hash(f, "sha1")] = (dname, f)
                            else:
                                extra.append((f, "%s/%s" % (dname, f.name)))
            self._emit(0.1, "Ищу файлы на Modrinth...")
            found, keys = {}, list(hashed)
            for i in range(0, len(keys), 200):
                found.update(http_post_json("https://api.modrinth.com/v2/version_files", {"hashes": keys[i:i + 200], "algorithm": "sha1"}))
            for h, (dname, f) in hashed.items():
                v = found.get(h)
                fl = next((x for x in v["files"] if (x.get("hashes") or {}).get("sha1") == h), None) if v else None
                if fl and pack_url_ok(fl["url"]):
                    index_files.append({"path": "%s/%s" % (dname, f.name), "hashes": {"sha1": h, "sha512": file_hash(f, "sha512")},
                                        "downloads": [fl["url"]], "fileSize": f.stat().st_size})
                else:
                    extra.append((f, "%s/%s" % (dname, f.name)))
            skip_dirs = set(EXPORT_SKIP_DIRS)
            if include_worlds:
                skip_dirs.discard("saves")
            for f in gdir.rglob("*"):
                if not f.is_file():
                    continue
                rel = f.relative_to(gdir)
                if rel.parts[0] in skip_dirs or f.name in EXPORT_SKIP_FILES or f.suffix in (".part", ".tmp"):
                    continue
                extra.append((f, rel.as_posix()))
            self._emit(0.5, "Собираю файл...")
            index = {"formatVersion": 1, "game": "minecraft", "versionId": "1.0.0", "name": p["name"],
                     "summary": "Exported from Prismora Launcher", "files": index_files, "dependencies": deps}
            tmp = Path(str(path) + ".tmp")
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("modrinth.index.json", json.dumps(index, ensure_ascii=False, indent=1))
                for n, (f, rel) in enumerate(extra):
                    z.write(f, "overrides/" + rel)
                    if n % 20 == 0:
                        self._emit(0.5 + 0.5 * n / max(len(extra), 1), "")
            os.replace(tmp, path)
            self._emit(1, "Готово")
            self._js("onPackDone(%s)" % json.dumps({"ok": True, "export": True, "msg": "Сборка сохранена: %s (на Modrinth найдено файлов: %d, вложено: %d)" % (path, len(index_files), len(extra))}))
        except Exception as e:
            log_err(e)
            self._js("onPackDone(%s)" % json.dumps({"ok": False, "export": True, "msg": ("Не удалось: %s" % e)[:200]}))
        finally:
            self._busy = False

    # ---- updates
    # ---- Banana ID
    def banana_scan(self, name):
        try:
            p = self._profile(name)
            if not p:
                return {"ok": False, "msg": "Сборка не найдена"}
            lang = "en" if self._cfg["settings"].get("lang") == "English" else "ru"
            console = scrub_text("\n".join(self._logbuf), self._secrets)
            res = banana_id.scan(lang, p, self._gamedir(name), self._cfg["settings"], total_ram_gb(), console,
                                 account=self._cfg.get("account"), root=ROOT)
            for f in res["findings"]:
                f["text"] = scrub_text(f["text"], self._secrets)
            res["ok"] = True
            res["code"] = banana_id.banana_code(self._cfg["account"].get("nick"))
            return res
        except Exception as e:
            log_err(e)
            return {"ok": False, "msg": str(e)[:150]}

    def banana_ascii_mods(self, name):
        """Переименовать моды с русскими буквами в названии файла: латиницей."""
        try:
            md = self._gamedir(name) / "mods"
            n = 0
            for f in sorted(md.iterdir()):
                if not f.is_file():
                    continue
                try:
                    f.name.encode("ascii")
                    continue
                except UnicodeEncodeError:
                    pass
                stem, dot, ext = f.name.partition(".")
                base = "".join(TR.get(c.lower(), c) for c in stem)
                base = re.sub(r"[^A-Za-z0-9._+-]+", "-", base).strip("-._") or "mod"
                new = md / (base + dot + ext)
                i = 2
                while new.exists():
                    new = md / ("%s-%d%s%s" % (base, i, dot, ext))
                    i += 1
                f.rename(new)
                n += 1
            return {"ok": True, "n": n}
        except Exception as e:
            log_err(e)
            return {"ok": False, "msg": str(e)[:120]}

    def banana_clean_parts(self, name):
        try:
            n = 0
            for f in (self._gamedir(name) / "mods").glob("*.part"):
                f.unlink()
                n += 1
            return {"ok": True, "n": n}
        except Exception as e:
            return {"ok": False, "msg": str(e)[:120]}

    def set_title(self, title):
        try:
            self._win.set_title("%s %s" % (str(title)[:60], VERSION))
        except Exception:
            pass

    def check_update(self, manual):
        repo = (self._cfg["settings"].get("update_repo") or "").strip()
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
            return {"ok": False, "msg": "Укажи репозиторий GitHub в настройках (владелец/репозиторий)"} if manual else {"ok": True, "new": False}
        if not manual and time.time() - self._cfg.get("upd_last", 0) < 6 * 3600:
            return {"ok": True, "new": False}
        try:
            r = http_json("https://api.github.com/repos/%s/releases/latest" % repo)
        except urllib.error.HTTPError as e:
            return {"ok": False, "msg": "Релизов пока нет" if e.code == 404 else "Не удалось проверить: ошибка %d" % e.code}
        except Exception as e:
            return {"ok": False, "msg": "Не удалось проверить: " + str(e)[:80]}
        self._cfg["upd_last"] = int(time.time())
        self._write()
        tag = r.get("tag_name", "")
        if vtuple(tag) > vtuple(VERSION):
            return {"ok": True, "new": True, "version": tag, "url": r.get("html_url", ""), "notes": (r.get("body") or "")[:400]}
        return {"ok": True, "new": False, "msg": "У тебя последняя версия (%s)" % VERSION}

    def open_url(self, url):
        if isinstance(url, str) and (url.startswith("https://github.com/") or url in banana_id.ALLOWED_URLS):
            webbrowser.open(url)

    # ---- installed content, mod updates
    def _kdir(self, name, kind):
        return self._gamedir(name) / KIND_DIRS.get(kind, "mods")

    def _safe_child(self, d, file):
        if os.path.basename(file) != file or not file:
            raise Exception("Некорректное имя файла")
        p = (d / file).resolve()
        if not is_inside(p, d):
            raise Exception("Некорректное имя файла")
        return p

    def installed_list(self, name, kind):
        try:
            d = self._kdir(name, kind)
            items = []
            if d.exists():
                for f in sorted(d.iterdir(), key=lambda x: x.name.lower()):
                    if kind == "world":
                        if f.is_dir():
                            size = sum(x.stat().st_size for x in f.rglob("*") if x.is_file())
                            items.append({"file": f.name, "title": f.name, "ver": "", "size": size, "enabled": True})
                    elif f.is_file() and f.name.lower().endswith((".jar", ".zip", ".jar.disabled", ".zip.disabled")):
                        en = not f.name.endswith(".disabled")
                        t, v = mod_meta(f) if kind == "mod" and f.suffix.lower() in (".jar", ".disabled") else (None, "")
                        items.append({"file": f.name, "title": t or f.name.replace(".disabled", ""), "ver": v, "size": f.stat().st_size, "enabled": en})
            return {"ok": True, "items": items}
        except Exception as e:
            return {"ok": False, "msg": str(e)[:120], "items": []}

    def installed_toggle(self, name, kind, file):
        try:
            p = self._safe_child(self._kdir(name, kind), file)
            q = p.with_name(p.name[:-9]) if p.name.endswith(".disabled") else p.with_name(p.name + ".disabled")
            os.replace(p, q)
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "msg": str(e)[:120]}

    def installed_delete(self, name, kind, file):
        try:
            p = self._safe_child(self._kdir(name, kind), file)
            shutil.rmtree(p) if p.is_dir() else p.unlink()
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "msg": str(e)[:120]}

    def _start_job(self, fn):
        if self._busy or self._running():
            return {"ok": False, "msg": "Дождись окончания текущей операции"}
        self._busy = True

        def run():
            try:
                res = fn()
                info = {"ok": True, "msg": res} if isinstance(res, str) else dict(res, ok=True)
            except Exception as e:
                log_err(e)
                info = {"ok": False, "msg": ("Не удалось: %s" % e)[:200]}
            finally:
                self._busy = False
            self._js("onPackDone(%s)" % json.dumps(info))

        threading.Thread(target=run, daemon=True).start()
        return {"ok": True}

    def _mod_hashes(self, p, only=None):
        mdir = self._gamedir(p["name"]) / "mods"
        out = {}
        if mdir.exists():
            for f in mdir.glob("*.jar"):
                if only is None or f.name in only:
                    out[file_hash(f, "sha1")] = f
        return out

    def _update_query(self, p, hashes):
        body = {"hashes": list(hashes), "algorithm": "sha1", "loaders": [p["loader"].lower()], "game_versions": [p["version"]]}
        return http_post_json("https://api.modrinth.com/v2/version_files/update", body)

    def mods_updates(self, name):
        p = self._profile(name)
        if not p or p["loader"] == "Vanilla":
            return {"ok": False, "msg": "Для модов нужна сборка с загрузчиком"}
        try:
            hs = self._mod_hashes(p)
            if not hs:
                return {"ok": True, "items": []}
            cur = http_post_json("https://api.modrinth.com/v2/version_files", {"hashes": list(hs), "algorithm": "sha1"})
            upd = self._update_query(p, hs)
            items = []
            for h, f in hs.items():
                c, u = cur.get(h), upd.get(h)
                if c and u and u["id"] != c["id"]:
                    t, _ = mod_meta(f)
                    items.append({"file": f.name, "title": t or f.name, "from": c.get("version_number", ""), "to": u.get("version_number", "")})
            return {"ok": True, "items": items}
        except Exception as e:
            return {"ok": False, "msg": "Нет связи с Modrinth: " + str(e)[:80]}

    def mods_update_apply(self, name, files):
        p = self._profile(name)
        if not p:
            return {"ok": False, "msg": "Сборка не найдена"}
        files = set(files or [])

        def fn():
            gdir = self._gamedir(p["name"])
            mdir = gdir / "mods"
            hs = self._mod_hashes(p, files)
            upd = self._update_query(p, hs) if hs else {}
            if self._cfg["settings"].get("backup", True) and any((gdir / "saves").glob("*/level.dat")):
                self._backup_all(p, 0, 0.4)
            todo = [(f, upd[h]) for h, f in hs.items() if upd.get(h)]
            n = 0
            for f, u in todo:
                fl = next((x for x in u["files"] if x.get("primary")), u["files"][0])
                hh = fl.get("hashes") or {}
                new = mdir / os.path.basename(fl["filename"])
                self._emit(0.4 + 0.6 * n / max(len(todo), 1), "Обновляю " + f.name[:30])
                download(fl["url"], new, sha1=hh.get("sha1"), sha512=hh.get("sha512"), timeout=90)
                if new.resolve() != f.resolve():
                    f.unlink()
                n += 1
            self._emit(1, "Готово")
            return "Обновлено модов: %d" % n

        return self._start_job(fn)

    # ---- world backups
    def _bdir(self, p):
        d = ROOT / "backups" / (p.get("dir") or safe(p["name"]))
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _zip_world(self, wdir, dest, lo, hi):
        files = [f for f in wdir.rglob("*") if f.is_file() and f.name != "session.lock"]
        tmp = dest.with_name(dest.name + ".part")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for i, f in enumerate(files):
                z.write(f, (Path(wdir.name) / f.relative_to(wdir)).as_posix())
                if i % 25 == 0:
                    self._emit(lo + (hi - lo) * i / max(len(files), 1), "Копирую мир: " + wdir.name[:30])
        os.replace(tmp, dest)

    def _backup_all(self, p, lo, hi):
        saves = self._gamedir(p["name"]) / "saves"
        worlds = [w for w in saves.iterdir() if w.is_dir() and (w / "level.dat").exists()] if saves.exists() else []
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for i, w in enumerate(worlds):
            span = (hi - lo) / max(len(worlds), 1)
            self._zip_world(w, self._bdir(p) / ("%s__%s.zip" % (w.name, stamp)), lo + span * i, lo + span * (i + 1))
        return len(worlds)

    def backup_world(self, name, world):
        p = self._profile(name)
        if not p:
            return {"ok": False, "msg": "Сборка не найдена"}

        def fn():
            w = self._safe_child(self._gamedir(name) / "saves", world)
            if not w.is_dir():
                raise Exception("Мир не найден")
            self._zip_world(w, self._bdir(p) / ("%s__%s.zip" % (world, time.strftime("%Y%m%d-%H%M%S"))), 0, 1)
            self._emit(1, "Готово")
            return "Копия мира создана: " + world

        return self._start_job(fn)

    def backups_list(self, name):
        p = self._profile(name)
        if not p:
            return {"ok": False, "items": []}
        out = []
        for f in sorted(self._bdir(p).glob("*.zip"), key=lambda x: x.stat().st_mtime, reverse=True):
            out.append({"file": f.name, "world": f.name.split("__")[0], "time": int(f.stat().st_mtime), "size": f.stat().st_size})
        return {"ok": True, "items": out}

    def backup_restore(self, name, file):
        p = self._profile(name)
        if not p:
            return {"ok": False, "msg": "Сборка не найдена"}
        if self._running():
            return {"ok": False, "msg": "Сначала закрой игру"}
        try:
            zf = self._safe_child(self._bdir(p), file)
            saves = self._gamedir(name) / "saves"
            saves.mkdir(exist_ok=True)
            world = file.split("__")[0]
            suf = "restored" if self._cfg["settings"].get("lang") == "English" else "восстановлено"
            target, i = saves / ("%s (%s)" % (world, suf)), 2
            while target.exists():
                target = saves / ("%s (%s %d)" % (world, suf, i))
                i += 1
            base = target.resolve()
            with zipfile.ZipFile(zf) as z:
                for m in z.infolist():
                    parts = Path(m.filename).parts
                    if len(parts) < 2 or m.filename.endswith("/"):
                        continue
                    out = (target.joinpath(*parts[1:])).resolve()
                    if not is_inside(out, base):
                        continue
                    out.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(m) as src, open(out, "wb") as dst:
                        shutil.copyfileobj(src, dst)
            return {"ok": True, "msg": "Мир восстановлен как «%s». Старый мир не тронут." % target.name}
        except Exception as e:
            return {"ok": False, "msg": "Не удалось: " + str(e)[:100]}

    def backup_delete(self, name, file):
        p = self._profile(name)
        try:
            self._safe_child(self._bdir(p), file).unlink()
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "msg": str(e)[:100]}

    # ---- duplicate instance
    def profile_duplicate(self, name):
        src = self._profile(name)
        if not src:
            return {"ok": False, "msg": "Сборка не найдена"}

        def fn():
            self._ensure_dirs()
            suf = "copy" if self._cfg["settings"].get("lang") == "English" else "копия"
            base, new, i = "%s (%s)" % (name, suf), "%s (%s)" % (name, suf), 2
            while self._profile(new):
                new = "%s %d" % (base, i)
                i += 1
            prof = {k: v for k, v in src.items() if k not in ("dir", "last", "play", "friend")}
            prof["name"] = new
            self._cfg["profiles"].append(prof)
            self._ensure_dirs()
            sd, dd = self._gamedir(name), self._gamedir(new)
            try:
                files = [f for f in sd.rglob("*") if f.is_file() and f.suffix != ".part" and f.relative_to(sd).parts[0] not in ("logs", "crash-reports")]
                for i, f in enumerate(files):
                    t = dd / f.relative_to(sd)
                    t.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, t)
                    if i % 20 == 0:
                        self._emit(i / max(len(files), 1), "Копирую файлы...")
            except Exception:
                self._cfg["profiles"].remove(prof)
                shutil.rmtree(dd, ignore_errors=True)
                raise
            self._pending[new] = prof
            self._write()
            self._emit(1, "Готово")
            return {"msg": "Копия создана: " + new, "profile": prof}

        return self._start_job(fn)

    # ---- server status
    def servers_status(self, addrs):
        def one(a):
            try:
                return dict(mc_ping(a), addr=a)
            except Exception:
                return {"addr": a, "online": False}

        with ThreadPoolExecutor(max_workers=8) as ex:
            return {"ok": True, "items": list(ex.map(one, list(addrs or [])[:40]))}

    # ---- screenshots, folders
    def shots_list(self, name):
        d = self._gamedir(name) / "screenshots"
        items = []
        if d.exists():
            fs = [f for f in d.iterdir() if f.is_file() and f.suffix.lower() in (".png", ".jpg", ".jpeg")]
            for f in sorted(fs, key=lambda x: x.stat().st_mtime, reverse=True)[:300]:
                items.append({"file": f.name, "time": int(f.stat().st_mtime), "url": f.resolve().as_uri()})
        return {"ok": True, "items": items}

    def shot_open(self, name, file):
        try:
            open_path(str(self._safe_child(self._gamedir(name) / "screenshots", file)))
        except Exception:
            pass

    def shot_delete(self, name, file):
        try:
            self._safe_child(self._gamedir(name) / "screenshots", file).unlink()
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "msg": str(e)[:100]}

    def open_subfolder(self, name, sub):
        if sub in ("screenshots", "saves", "mods", "resourcepacks", "shaderpacks", "logs", "crash-reports"):
            d = self._gamedir(name) / sub
            d.mkdir(exist_ok=True)
            try:
                open_path(str(d))
            except Exception:
                pass

    # ---- Ely.by
    def _ely_post(self, path, payload):
        last = None
        for base in ELY_BASES:
            try:
                req = urllib.request.Request(base + path, data=json.dumps(payload).encode(), method="POST",
                                             headers=dict(UA, **{"Content-Type": "application/json"}))
                with urllib.request.urlopen(req, timeout=25) as r:
                    txt = r.read()
                return json.loads(txt) if txt else {}
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", "ignore")
                try:
                    j = json.loads(body)
                except Exception:
                    j = {}
                if e.code == 404:
                    last = e
                    continue
                raise ElyError(j.get("errorMessage") or j.get("error") or ("HTTP %s" % e.code))
            except urllib.error.URLError as e:
                last = e
        raise ElyError("Нет связи с Ely.by: %s" % last)

    def ely_login(self, login, password, code):
        if not login or not password:
            return {"ok": False, "msg": "Введи логин и пароль Ely.by"}
        try:
            ely = self._cfg.get("ely") or {}
            client = ely.get("clientToken") or uuid.uuid4().hex
            pw = password + (":" + code.strip() if code and code.strip() else "")
            r = self._ely_post("/authenticate", {"username": login, "password": pw, "clientToken": client, "requestUser": False})
            prof = r["selectedProfile"]
            self._cfg["ely"] = {"accessToken": r["accessToken"], "clientToken": client, "id": prof["id"], "name": prof["name"]}
            self._cfg["account"].update(type="ely", ely_name=prof["name"])
            self._write()
            return {"ok": True, "name": prof["name"], "msg": "Вход выполнен: " + prof["name"]}
        except ElyError as e:
            m = str(e)
            if "two factor" in m.lower() or "двух" in m.lower():
                m = "Нужен код двухфакторной защиты: впиши его в поле «Код 2FA» и нажми «Войти» ещё раз"
            return {"ok": False, "msg": m[:140]}
        except Exception as e:
            log_err(e)
            return {"ok": False, "msg": "Ошибка: " + str(e)[:100]}

    def _ely_token(self):
        ely = self._cfg["ely"]
        try:
            self._ely_post("/validate", {"accessToken": ely["accessToken"]})
        except ElyError:
            r = self._ely_post("/refresh", {"accessToken": ely["accessToken"], "clientToken": ely["clientToken"]})
            ely["accessToken"] = r["accessToken"]
            if r.get("selectedProfile"):
                ely["id"], ely["name"] = r["selectedProfile"]["id"], r["selectedProfile"]["name"]
            self._write()
        return ely

    def _authlib(self, status):
        jar = ROOT / "authlib-injector.jar"
        if jar.exists() and file_hash(jar, "sha256") == AUTHLIB["sha256"]:
            return str(jar)
        status("Скачиваю authlib-injector...")
        download(AUTHLIB["url"], jar, sha256=AUTHLIB["sha256"])
        return str(jar)

    def ms_url(self, client_id):
        if not client_id:
            return {"ok": False, "msg": "Сначала вставь Azure Client ID"}
        try:
            url, state, verifier = mll.microsoft_account.get_secure_login_data(client_id, REDIRECT)
            self._ms = (client_id, state, verifier)
            webbrowser.open(url)
            return {"ok": True, "msg": "Войди в браузере, потом скопируй адрес из строки браузера и вставь ниже."}
        except Exception as e:
            return {"ok": False, "msg": "Ошибка: " + str(e)}

    def ms_finish(self, link):
        if not self._ms:
            return {"ok": False, "msg": "Сначала нажми «Открыть вход Microsoft»"}
        try:
            cid, state, verifier = self._ms
            code = mll.microsoft_account.parse_auth_code_url(link, state)
            acc = mll.microsoft_account.complete_login(cid, None, REDIRECT, code, verifier)
            self._cfg["ms"] = acc
            self._cfg["account"].update(type="microsoft", ms_name=acc["name"], client_id=cid)
            self._write()
            return {"ok": True, "name": acc["name"], "msg": "Вход выполнен: " + acc["name"]}
        except Exception as e:
            return {"ok": False, "msg": "Ошибка входа: " + str(e)}

    def mods_search(self, query, version, loader, kind="mod", sort="downloads"):
        try:
            if kind == "world":
                return {"ok": False, "msg": "Карт на Modrinth нет. Переключи источник на CurseForge."}
            facets = [["project_type:" + kind]] + ([] if kind == "modpack" else [["versions:" + version]])
            if kind == "mod":
                facets.append(["categories:" + loader.lower()])
            url = "https://api.modrinth.com/v2/search?" + urllib.parse.urlencode(
                {"query": query, "limit": 20, "facets": json.dumps(facets),
                 "index": sort if sort in ("downloads", "newest", "updated") else "relevance"})
            hits = http_json(url)["hits"]
            return {"ok": True, "items": [{"id": h["project_id"], "title": h["title"], "desc": h["description"], "icon": h.get("icon_url") or "", "author": h.get("author") or "", "downloads": h.get("downloads", 0)} for h in hits]}
        except Exception as e:
            return {"ok": False, "msg": "Нет связи с Modrinth: " + str(e)}

    def _install_mod(self, pid, version, loader, mdir, seen, depth, kind="mod"):
        if pid in seen:
            return 0
        seen.add(pid)
        params = {"game_versions": json.dumps([version])}
        if kind == "mod":
            params["loaders"] = json.dumps([loader.lower()])
        vs = http_json(f"https://api.modrinth.com/v2/project/{pid}/version?" + urllib.parse.urlencode(params))
        if not vs:
            raise Exception("Нет версии под этот профиль")
        v = vs[0]
        f = next((x for x in v["files"] if x.get("primary")), v["files"][0])
        hs = f.get("hashes") or {}
        download(f["url"], mdir / os.path.basename(f["filename"]), sha1=hs.get("sha1"), sha512=hs.get("sha512"))
        n = 1
        if kind == "mod" and depth < 3:
            for d in v.get("dependencies", []):
                if d.get("dependency_type") == "required" and d.get("project_id"):
                    try:
                        n += self._install_mod(d["project_id"], version, loader, mdir, seen, depth + 1)
                    except Exception:
                        pass
        return n

    def mod_install(self, pid, profile_name, kind="mod"):
        p = self._profile(profile_name)
        if not p or (kind == "mod" and p["loader"] == "Vanilla"):
            return {"ok": False, "msg": "Для модов нужен профиль с Fabric или Forge"}
        try:
            mdir = self._gamedir(p["name"]) / KIND_DIRS.get(kind, "mods")
            mdir.mkdir(exist_ok=True)
            n = self._install_mod(pid, p["version"], p["loader"], mdir, set(), 0, kind)
            hint = " Для шейдеров нужен мод Iris." if kind == "shader" else ""
            return {"ok": True, "msg": f"Установлено файлов: {n}." + hint}
        except Exception as e:
            return {"ok": False, "msg": "Не удалось: " + str(e)}

    def play(self, name, server=None):
        if self._busy:
            return {"ok": False, "msg": "Уже идёт загрузка"}
        if self._running():
            return {"ok": False, "msg": "Игра уже запущена"}
        p = self._profile(name)
        if not p:
            return {"ok": False, "msg": "Профиль не найден"}
        if self._cfg["account"]["type"] == "microsoft" and not (self._cfg.get("ms") or {}).get("refresh_token"):
            return {"ok": False, "msg": "Сначала войди через Microsoft в Настройках"}
        if self._cfg["account"]["type"] == "ely" and not (self._cfg.get("ely") or {}).get("accessToken"):
            return {"ok": False, "msg": "Сначала войди через Ely.by в Настройках"}
        self._busy = True
        self._logbuf, self._cause, self._killed, self._secrets = [], "", False, []
        threading.Thread(target=self._run, args=(p, server), daemon=True).start()
        return {"ok": True}

    def _run(self, prof, server):
        try:
            cfg, s = self._cfg, self._cfg["settings"]
            mc, loader = prof["version"], prof["loader"]
            state = {"max": 1}

            def status(t):
                self._js("onStatus(%s)" % json.dumps(t[:60]))

            def progress(v):
                if time.time() - self._last > 0.12:
                    self._last = time.time()
                    self._js("onProgress(%.3f)" % min(1, v / max(state["max"], 1)))

            cb = {"setStatus": status, "setProgress": progress, "setMax": lambda m: state.update(max=m or 1)}

            if cfg["account"]["type"] == "microsoft":
                status("Обновляю вход Microsoft...")
                ms = mll.microsoft_account.complete_refresh(cfg["account"]["client_id"], None, REDIRECT, cfg["ms"]["refresh_token"])
                cfg["ms"] = ms
                self._write()
                name, uid, token = ms["name"], ms["id"], ms["access_token"]
            elif cfg["account"]["type"] == "ely":
                status("Проверяю вход Ely.by...")
                ely = self._ely_token()
                name, uid, token = ely["name"], ely["id"], ely["accessToken"]
            else:
                name = cfg["account"]["nick"] or "Player"
                uid, token = offline_uuid(name), "0"

            if prof.get("friend"):
                status("Синхронизирую сборку с другом...")
                self._sync_friend(prof, status)
            status("Скачиваю игру...")
            mll.install.install_minecraft_version(mc, str(ROOT), callback=cb)

            exe = prof.get("java") or s.get("java") or None
            if not exe:
                try:
                    rt = pick_runtime(mc)
                    mll.runtime.install_jvm_runtime(rt, str(ROOT), callback=cb)
                    exe = mll.runtime.get_executable_path(rt, str(ROOT))
                except Exception as e:
                    log_err(e)
                    exe = None
                    if IS_MAC:
                        status("Для этой версии нет готовой Java под твой Mac: нужна своя Java (например Azul Zulu), укажи её в настройках")
            vid = self._install_loader(prof, mc, loader, exe, cb, status)

            gdir = self._gamedir(prof["name"])
            ram = int(prof.get("ram") or s.get("ram", 4))
            opts = {"username": name, "uuid": uid, "token": token, "gameDirectory": ascii_path(gdir),
                    "jvmArguments": ["-Dfile.encoding=UTF-8", "-Dstdout.encoding=UTF-8", "-Dstderr.encoding=UTF-8",
                                     "-Dsun.stdout.encoding=UTF-8", "-Dsun.stderr.encoding=UTF-8",
                                     f"-Xmx{ram}G", f"-Xms{min(ram, 2)}G"] + jvm_split(prof.get("jvm") or s.get("jvm", "")),
                    "launcherName": APP, "launcherVersion": VERSION}
            if cfg["account"]["type"] == "ely":
                opts["jvmArguments"].insert(0, "-javaagent:%s=%s" % (ascii_path(self._authlib(status)), ELY_API))
            if exe:
                opts["executablePath"] = ascii_path(exe)
            nums = re.findall(r"\d+", s.get("res", ""))
            if len(nums) == 2:
                opts.update(customResolution=True, resolutionWidth=nums[0], resolutionHeight=nums[1])
            if server:
                host, _, port = server.partition(":")
                opts["server"] = host
                if port:
                    opts["port"] = port
            if cfg["account"]["type"] == "offline" and (ROOT / "skin.png").exists():
                self._offline_skin(name, gdir, prof, status)
            if s.get("verify", True):
                warns = self._mod_warnings(prof)
                if warns:
                    lines = ["[Prismora] Предупреждение: " + w for w in warns]
                    self._logbuf.extend(lines)
                    self._js("onLog(%s)" % json.dumps(lines))
                    status("Предупреждений о модах: %d (см. «Логи»)" % len(warns))
            cmd = mll.command.get_minecraft_command(vid, ascii_path(ROOT), opts)
            flags = 0x08000000 if os.name == "nt" else 0
            acc = cfg["account"]["type"]
            self._secrets = [x for x in (token if token != "0" else "", uid if acc != "offline" else "",
                                         uid.replace("-", "") if acc != "offline" else "",
                                         (cfg.get("ely") or {}).get("clientToken", "")) if x]
            self._logbuf.append(scrub_text("$ " + " ".join(cmd), self._secrets))
            status("Запуск игры...")
            if s.get("close"):
                lf = open(gdir / "game.log", "w", encoding="utf-8", errors="replace")
                subprocess.Popen(cmd, cwd=str(gdir), stdout=lf, stderr=subprocess.STDOUT, creationflags=flags)
                self._js("onDone(true,'Игра запущена')")
                time.sleep(1.5)
                self._win.destroy()
            else:
                proc = subprocess.Popen(cmd, cwd=str(gdir), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                                        bufsize=1, creationflags=flags)
                self._proc = proc
                self._snap = None
                threading.Thread(target=self._snap_mods, args=(prof,), daemon=True).start()
                self._play_start = int(time.time())
                self._presence_play(prof)
                self._js("onGameState(true)")
                self._js("onDone(true,'Игра запущена')")
                threading.Thread(target=self._pump, args=(proc, prof, gdir, time.time(), ram), daemon=True).start()
        except Exception as e:
            log_err(e)
            msg = "%s: %s" % (type(e).__name__, e)
            self._logbuf.append(scrub_text("[Prismora] Ошибка запуска: " + msg + "\n" + traceback.format_exc(), self._secrets))
            self._cause = "Ошибка запуска: " + msg[:140]
            self._js("onDone(false,%s)" % json.dumps(("Ошибка: " + msg)[:160]))
            self._js("onCrash(%s)" % json.dumps({"rc": None, "cause": "Не удалось запустить игру", "detail": msg[:200], "has_crash": False}))
        finally:
            self._busy = False


def main():
    if not single_instance():
        return
    api = Api()
    try:
        import atexit
        atexit.register(api._rpc.close)
    except Exception:
        pass
    win = webview.create_window(f"{APP} {VERSION}", str(UI), js_api=api, width=1240, height=780, min_size=(980, 640))
    api._win = win
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Prismora.Launcher")
    except Exception:
        pass
    try:
        webview.start(icon=str(ICON))
    except TypeError:
        webview.start()


if __name__ == "__main__":
    main()
