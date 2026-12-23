"""Banana ID: диагностика сборки и логов без ИИ.

Работает по набору правил: ищет в логах известные ошибки, проверяет моды,
Java и память, и для каждой находки даёт понятный совет и кнопку исправления.
Модуль не зависит от окна лаунчера, поэтому его можно тестировать отдельно.
"""
import hashlib
import io
import json
import platform
import re
import sys
import time
import zipfile
from pathlib import Path

BUILTIN_IDS = {"minecraft", "java", "fabricloader", "fabric-loader", "quilt_loader", "forge", "neoforge",
               "fml", "javafml", "lowcodefml", "mixinextras_builtin"}
SEV_ORDER = {"error": 0, "warn": 1, "info": 2, "ok": 3}

# Библиотеки: фрагмент имени класса в ошибке -> (название, запрос для поиска, для какого загрузчика)
LIBS = [
    ("net/fabricmc/fabric/", "Fabric API", "fabric api", ("Fabric", "Quilt")),
    ("net.fabricmc.fabric.", "Fabric API", "fabric api", ("Fabric", "Quilt")),
    ("me/shedaniel/clothconfig2", "Cloth Config API", "cloth config", None),
    ("me.shedaniel.clothconfig2", "Cloth Config API", "cloth config", None),
    ("dev/architectury", "Architectury API", "architectury api", None),
    ("dev.architectury", "Architectury API", "architectury api", None),
    ("software/bernie/geckolib", "GeckoLib", "geckolib", None),
    ("software.bernie.geckolib", "GeckoLib", "geckolib", None),
    ("net/fabricmc/language/kotlin", "Fabric Language Kotlin", "fabric language kotlin", ("Fabric", "Quilt")),
    ("thedarkcolour/kotlinforforge", "Kotlin for Forge", "kotlin for forge", ("Forge", "NeoForge")),
    ("io/wispforest/owo", "owo-lib", "owo-lib", None),
    ("dev/isxander/yacl", "YetAnotherConfigLib", "yetanotherconfiglib", None),
    ("com/llamalad7/mixinextras", "MixinExtras", "mixinextras", None),
    ("com/supermartijn642/core", "SuperMartijn642's Core Lib", "supermartijn642 core lib", None),
    ("net/blay09/mods/balm", "Balm", "balm", None),
]

GPU_PAGES = {
    "nvidia": ("NVIDIA", "https://www.nvidia.com/Download/index.aspx"),
    "amd": ("AMD", "https://www.amd.com/en/support"),
    "intel": ("Intel", "https://www.intel.com/content/www/us/en/download-center/home.html"),
}
ALLOWED_URLS = {"https://console.curseforge.com/", "https://adoptium.net/"} | {v[1] for v in GPU_PAGES.values()}


def banana_code(nick):
    h = hashlib.md5(("banana:" + (nick or "Player")).encode()).hexdigest()
    return "Banana#" + h[:4].upper()


def T(lang, ru, en):
    return en if lang == "en" else ru


def java_for(mc):
    m = re.match(r"^1\.(\d+)(?:\.(\d+))?", mc or "")
    if not m:
        return 21
    mi, pa = int(m.group(1)), int(m.group(2) or 0)
    if mi >= 21 or (mi == 20 and pa >= 5):
        return 21
    if mi >= 18:
        return 17
    if mi == 17:
        return 16
    return 8


def vt(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:3])


def _cmp(a, b):
    n = max(len(a), len(b))
    a, b = a + (0,) * (n - len(a)), b + (0,) * (n - len(b))
    return (a > b) - (a < b)


def mc_range_ok(rng, mc):
    """True/False, либо None, если диапазон непонятен (тогда не ругаемся)."""
    cur = vt(mc)
    if not cur or not re.match(r"^\d+(\.\d+)*$", mc or ""):
        return None
    if isinstance(rng, (list, tuple)):
        rs = [mc_range_ok(r, mc) for r in rng]
        if any(r is True for r in rs):
            return True
        return None if any(r is None for r in rs) else False
    rng = str(rng or "").strip()
    if not rng or rng == "*":
        return True
    mv = re.fullmatch(r"([\[(])\s*([\d.]*)\s*,\s*([\d.]*)\s*([\])])", rng)
    if mv:  # maven-диапазон Forge
        lo, hi = vt(mv.group(2)), vt(mv.group(3))
        if lo:
            c = _cmp(cur, lo)
            if c < 0 or (c == 0 and mv.group(1) == "("):
                return False
        if hi:
            c = _cmp(cur, hi)
            if c > 0 or (c == 0 and mv.group(4) == ")"):
                return False
        return True
    ok = True
    for part in re.split(r"\s+", rng):
        m = re.fullmatch(r"(>=|<=|>|<|=|~|\^)?([\dxX*.]+)", part)
        if not m:
            return None
        op, ver = m.group(1) or "", m.group(2)
        if re.search(r"[xX*]", ver):
            base = vt(ver.split("x")[0].split("X")[0].split("*")[0])
            res = cur[:len(base)] == base
        else:
            v = vt(ver)
            if not v:
                return None
            if op == ">=":
                res = _cmp(cur, v) >= 0
            elif op == "<=":
                res = _cmp(cur, v) <= 0
            elif op == ">":
                res = _cmp(cur, v) > 0
            elif op == "<":
                res = _cmp(cur, v) < 0
            elif op == "~":
                res = _cmp(cur, v) >= 0 and cur[:2] == (v + (0, 0))[:2]
            elif op == "^":
                res = _cmp(cur, v) >= 0 and cur[:1] == v[:1]
            else:  # точная версия или неполная (1.20 = 1.20.*)
                res = cur[:len(v)] == v if len(v) < 3 else _cmp(cur, v) == 0
        ok = ok and res
    return ok


def _toml_blocks(text):
    mods = re.findall(r'modId\s*=\s*"([^"]+)"', text.split("[[dependencies", 1)[0])
    deps = []
    for m in re.finditer(r"\[\[dependencies\.([\w\-.]+)\]\](.*?)(?=\n\s*\[\[|\Z)", text, re.S):
        body = m.group(2)
        mid = re.search(r'modId\s*=\s*"([^"]+)"', body)
        if not mid:
            continue
        mand = re.search(r"mandatory\s*=\s*true", body) or re.search(r'type\s*=\s*"required"', body)
        rng = re.search(r'versionRange\s*=\s*"([^"]*)"', body)
        deps.append({"owner": m.group(1), "id": mid.group(1), "mandatory": bool(mand), "range": rng.group(1) if rng else ""})
    return mods, deps


def _read_jar(z, depth=0):
    """Возвращает данные мода из открытого zip: ids, provides, deps, kind, name."""
    names = set(z.namelist())
    info = {"ids": set(), "deps": [], "kind": None, "name": "", "mc": None}
    if "fabric.mod.json" in names:
        j = json.loads(z.read("fabric.mod.json").decode("utf-8", "ignore"))
        info["kind"] = "fabric"
        info["ids"].add(j.get("id", ""))
        info["ids"].update(p if isinstance(p, str) else p.get("id", "") for p in (j.get("provides") or []))
        info["name"] = j.get("name") or j.get("id", "")
        for k, v in (j.get("depends") or {}).items():
            if k == "minecraft":
                info["mc"] = v
            else:
                info["deps"].append({"id": k, "range": v})
        if depth < 2:
            for ent in j.get("jars") or []:
                f = ent.get("file") if isinstance(ent, dict) else None
                if f and f in names:
                    try:
                        with zipfile.ZipFile(io.BytesIO(z.read(f))) as zz:
                            info["ids"] |= _read_jar(zz, depth + 1)["ids"]
                    except Exception:
                        pass
    elif "quilt.mod.json" in names:
        j = json.loads(z.read("quilt.mod.json").decode("utf-8", "ignore")).get("quilt_loader", {})
        info["kind"] = "quilt"
        info["ids"].add(j.get("id", ""))
        info["name"] = j.get("id", "")
        info["ids"].update(p if isinstance(p, str) else p.get("id", "") for p in (j.get("provides") or []))
        if depth < 2:
            for f in names:
                if f.startswith("META-INF/jars/") and f.endswith(".jar"):
                    try:
                        with zipfile.ZipFile(io.BytesIO(z.read(f))) as zz:
                            info["ids"] |= _read_jar(zz, depth + 1)["ids"]
                    except Exception:
                        pass
    else:
        for fn, kind in (("META-INF/neoforge.mods.toml", "neoforge"), ("META-INF/mods.toml", "forge")):
            if fn in names:
                mods, deps = _toml_blocks(z.read(fn).decode("utf-8", "ignore"))
                info["kind"] = kind
                info["ids"].update(mods)
                info["name"] = mods[0] if mods else ""
                for d in deps:
                    if d["id"] == "minecraft":
                        info["mc"] = d["range"]
                    elif d["mandatory"]:
                        info["deps"].append(d)
                break
        else:
            if "mcmod.info" in names:
                info["kind"] = "legacy"
    info["ids"].discard("")
    return info


def read_mods(mdir):
    out = []
    if not mdir.exists():
        return out
    for f in sorted(mdir.glob("*.jar")):
        item = {"file": f.name, "broken": False, "ids": set(), "deps": [], "kind": None, "name": f.stem, "mc": None}
        try:
            with zipfile.ZipFile(f) as z:
                item.update(_read_jar(z))
                item["name"] = item["name"] or f.stem
        except Exception:
            item["broken"] = True
        out.append(item)
    return out


def java_major_of(path):
    """Версия Java по файлу release рядом с исполняемым файлом. None, если не удалось."""
    try:
        p = Path(path)
        for d in (p.parent.parent, p.parent, p):
            rel = d / "release"
            if rel.is_file():
                m = re.search(r'JAVA_VERSION="([^"]+)"', rel.read_text(errors="ignore"))
                if m:
                    v = m.group(1)
                    return int(v.split(".")[1]) if v.startswith("1.") else int(re.match(r"\d+", v).group(0))
    except Exception:
        pass
    return None


def _f(ftype, label, **kw):
    d = {"type": ftype, "label": label}
    d.update(kw)
    return d


def _find_file(mods, hint):
    h = (hint or "").lower()
    if not h:
        return None
    for m in mods:
        if h in {i.lower() for i in m["ids"]}:
            return m
    for m in mods:
        if h in m["file"].lower() or h in (m["name"] or "").lower():
            return m
    return None


def _rec_ram(n):
    return 8 if n >= 150 else 6 if n >= 80 else 4 if n >= 30 else 3 if n >= 10 else 2


def read_logs(gdir, console=""):
    latest_p = Path(gdir) / "logs" / "latest.log"
    latest = ""
    lt = 0
    try:
        latest = latest_p.read_text(encoding="utf-8", errors="replace")[-400000:]
        lt = latest_p.stat().st_mtime
    except Exception:
        pass
    crash = ""
    try:
        files = list((Path(gdir) / "crash-reports").glob("crash-*.txt"))
        if files:
            f = max(files, key=lambda x: x.stat().st_mtime)
            if not lt or f.stat().st_mtime >= lt - 900:
                crash = f.read_text(encoding="utf-8", errors="replace")[-300000:]
    except Exception:
        pass
    return crash, latest, (console or "")[-300000:]


def scan(lang, prof, gdir, settings, ram_gb, console="", extra_text=None, account=None, root=None):
    """Главная функция. Возвращает {"findings": [...], "summary": {...}, "had_logs": bool}."""
    F = []
    gdir = Path(gdir)
    mc = prof.get("version", "")
    loader = prof.get("loader", "Vanilla")
    mods = read_mods(gdir / "mods")
    enabled_ids = set()
    for m in mods:
        enabled_ids |= m["ids"]

    def add(fid, sev, ru_title, en_title, ru_text, en_text, fixes=None):
        F.append({"id": fid, "sev": sev, "title": T(lang, ru_title, en_title), "text": T(lang, ru_text, en_text), "fixes": fixes or []})

    # ---------- Java и память ----------
    need = java_for(mc)
    jpath = (prof.get("java") or settings.get("java") or "").strip()
    if jpath:
        maj = java_major_of(jpath)
        if maj and maj < need:
            add("java_old", "error", "Выбрана слишком старая Java", "The selected Java is too old",
                "Для Minecraft %s нужна Java %d, а указана Java %d. Игра не запустится." % (mc, need, maj),
                "Minecraft %s needs Java %d, but Java %d is set. The game will not start." % (mc, need, maj),
                [_f("java_auto", T(lang, "Использовать Java автоматически", "Use Java automatically"))])
        elif maj and need == 8 and maj >= 17 and loader in ("Forge",):
            add("java_new", "warn", "Для этой версии Forge нужна Java 8", "This Forge version needs Java 8",
                "Для Minecraft %s Forge работает на Java 8, а указана Java %d." % (mc, maj),
                "Forge on Minecraft %s runs on Java 8, but Java %d is set." % (mc, maj),
                [_f("java_auto", T(lang, "Использовать Java автоматически", "Use Java automatically"))])
        elif maj is None:
            add("java_unknown", "info", "Своя Java: версию определить не удалось", "Custom Java: version could not be detected",
                "Проверь вручную, что это Java %d или новее. Если игра не стартует, верни автоматический выбор." % need,
                "Check that this is Java %d or newer. If the game does not start, switch back to automatic." % need,
                [_f("java_auto", T(lang, "Использовать Java автоматически", "Use Java automatically"))])
    mac_arm = sys.platform == "darwin" and platform.machine() == "arm64"
    mm_old = re.match(r"^1\.(\d+)", mc or "")
    if mac_arm and mm_old and int(mm_old.group(1)) < 19:
        add("mac_arm", "info", "Старая версия игры на Mac с чипом Apple", "Old game version on an Apple-silicon Mac",
            "Версии до 1.19 не имеют библиотек для чипов M1 и новее, поэтому могут не запуститься. Выбери 1.19 или новее, либо укажи в настройках Java для Intel (x64), она работает через Rosetta.",
            "Versions before 1.19 have no libraries for M1 and newer chips and may fail to start. Pick 1.19 or newer, or set an Intel (x64) Java in settings, which runs through Rosetta.")
    ram = int(prof.get("ram") or settings.get("ram", 4) or 4)
    n = len(mods)
    if ram_gb and ram > ram_gb * 0.75:
        safe = max(2, int(ram_gb * 0.5))
        add("ram_high", "warn", "Выделено слишком много памяти", "Too much memory allocated",
            "Выделено %d ГБ из %s ГБ. Системе и игре будет тесно, возможны лаги и вылеты." % (ram, ram_gb),
            "%d GB of %s GB is allocated. The system and the game will be starved, expect lag and crashes." % (ram, ram_gb),
            [_f("ram_set", T(lang, "Поставить %d ГБ" % safe, "Set %d GB" % safe), gb=safe)])
    elif loader != "Vanilla":
        rec = _rec_ram(n)
        if ram < rec and (not ram_gb or rec <= ram_gb * 0.75):
            add("ram_low", "warn", "Мало памяти для такого числа модов", "Not enough memory for this many mods",
                "Модов: %d, выделено %d ГБ. Рекомендуется от %d ГБ." % (n, ram, rec),
                "Mods: %d, allocated %d GB. %d GB or more is recommended." % (n, ram, rec),
                [_f("ram_set", T(lang, "Поставить %d ГБ" % rec, "Set %d GB" % rec), gb=rec)])

    # ---------- кириллица и спецсимволы ----------
    def non_ascii(x):
        try:
            str(x).encode("ascii")
            return False
        except UnicodeEncodeError:
            return True
    if root and non_ascii(root):
        add("path_nonascii", "info", "В пути к данным лаунчера есть русские буквы", "The launcher data path contains non-Latin letters",
            "Лаунчер обходит это короткими именами Windows. Если игра всё равно не стартует с ошибкой про путь или библиотеки, создай папку C:\\Prismora, перенеси в неё содержимое папки .prismora и задай переменную окружения PRISMORA_HOME=C:\\Prismora.",
            "The launcher works around this with Windows short names. If the game still fails with a path or library error, create C:\\Prismora, move the contents of the .prismora folder there and set the environment variable PRISMORA_HOME=C:\\Prismora.")
    acc = account or {}
    nick = acc.get("nick") or ""
    if acc.get("type") in ("offline", "ely") and nick and not re.fullmatch(r"[A-Za-z0-9_]{3,16}", nick):
        add("nick_chars", "warn", "Ник с русскими буквами или пробелами", "Nickname with non-Latin letters or spaces",
            "Серверы и многие моды ждут ник из латиницы, цифр и «_», от 3 до 16 символов. Иначе возможны вылеты и «Invalid username».",
            "Servers and many mods expect a nickname of Latin letters, digits and “_”, 3 to 16 characters. Otherwise crashes and “Invalid username” are possible.",
            [_f("view", T(lang, "Открыть настройки", "Open settings"), view="set")])
    bad_mods = [m["file"] for m in mods if non_ascii(m["file"])]
    if bad_mods:
        add("mods_nonascii", "warn", "Русские буквы в названиях файлов модов", "Non-Latin letters in mod file names",
            "Файлов: %d (%s). На части систем Forge и Java не читают такие имена и вылетают." % (len(bad_mods), ", ".join(bad_mods[:3])),
            "Files: %d (%s). On some systems Forge and Java cannot read such names and crash." % (len(bad_mods), ", ".join(bad_mods[:3])),
            [_f("ascii_mods", T(lang, "Переименовать латиницей", "Rename with Latin letters"))])

    # ---------- моды ----------
    ids_seen = {}
    for m in mods:
        if m["broken"]:
            add("broken_" + m["file"], "warn", "Повреждённый файл мода", "Corrupted mod file",
                "%s не открывается как мод. Файл мог недокачаться." % m["file"],
                "%s cannot be opened as a mod. The download may be incomplete." % m["file"],
                [_f("mod_off", T(lang, "Отключить файл", "Disable file"), file=m["file"])])
            continue
        k = m["kind"]
        wrong = None
        if loader == "Vanilla" and k in ("fabric", "quilt", "forge", "neoforge", "legacy"):
            wrong = ("ru", "в сборке Vanilla моды не загрузятся", "mods do not load in a Vanilla profile")
        elif loader == "Fabric" and k in ("forge", "neoforge", "legacy"):
            wrong = ("ru", "это мод для Forge, а сборка на Fabric", "this is a Forge mod, but the profile is Fabric")
        elif loader in ("Forge", "NeoForge") and k in ("fabric", "quilt"):
            wrong = ("ru", "это мод для Fabric, а сборка на %s" % loader, "this is a Fabric mod, but the profile is %s" % loader)
        if wrong:
            add("wrong_" + m["file"], "error", "Мод для другого загрузчика", "Mod for a different loader",
                "%s: %s." % (m["file"], wrong[1]), "%s: %s." % (m["file"], wrong[2]),
                [_f("mod_off", T(lang, "Отключить мод", "Disable mod"), file=m["file"])])
            continue
        for i in m["ids"]:
            if i in ids_seen and ids_seen[i] != m["file"]:
                add("dup_" + i, "error", "Два файла одного мода", "Two files of the same mod",
                    "Мод «%s» лежит в двух файлах: %s и %s. Игра не запустится." % (i, ids_seen[i], m["file"]),
                    "Mod “%s” is in two files: %s and %s. The game will not start." % (i, ids_seen[i], m["file"]),
                    [_f("mod_off", T(lang, "Отключить %s" % m["file"], "Disable %s" % m["file"]), file=m["file"])])
            ids_seen[i] = m["file"]
        if m["mc"] is not None and mc_range_ok(m["mc"], mc) is False:
            add("mcver_" + m["file"], "error", "Мод не подходит к этой версии игры", "Mod does not match this game version",
                "%s рассчитан на Minecraft %s, а в сборке %s." % (m["file"], m["mc"] if isinstance(m["mc"], str) else ", ".join(map(str, m["mc"])), mc),
                "%s targets Minecraft %s, but the profile uses %s." % (m["file"], m["mc"] if isinstance(m["mc"], str) else ", ".join(map(str, m["mc"])), mc),
                [_f("mod_off", T(lang, "Отключить мод", "Disable mod"), file=m["file"]),
                 _f("find_mod", T(lang, "Найти версию для %s" % mc, "Find a version for %s" % mc), query=m["name"])])
    # зависимости
    missing = {}
    for m in mods:
        if m["broken"] or not m["kind"]:
            continue
        ok_kind = (loader in ("Fabric", "Quilt") and m["kind"] in ("fabric", "quilt")) or \
                  (loader in ("Forge", "NeoForge") and m["kind"] in ("forge", "neoforge"))
        if not ok_kind:
            continue
        for d in m["deps"]:
            did = d["id"]
            if did in BUILTIN_IDS or did in enabled_ids:
                continue
            if did.startswith("fabric") and "fabric-api" in enabled_ids:
                continue
            missing.setdefault(did, []).append(m)
    for did, owners in missing.items():
        q = "fabric api" if did.startswith("fabric") else did.replace("_", " ")
        names = ", ".join(sorted({o["name"] or o["file"] for o in owners})[:4])
        add("dep_" + did, "error", "Не хватает мода «%s»" % (("Fabric API") if did.startswith("fabric") else did),
            "Missing mod “%s”" % (("Fabric API") if did.startswith("fabric") else did),
            "Он нужен для: %s. Без него игра не запустится." % names,
            "Required by: %s. The game will not start without it." % names,
            [_f("find_mod", T(lang, "Найти и установить", "Find and install"), query=q)] +
            [_f("mod_off", T(lang, "Отключить %s" % o["file"], "Disable %s" % o["file"]), file=o["file"]) for o in owners[:2]])
    # известные конфликты
    low = {m["file"].lower(): m for m in mods}
    optifine = next((m for m in mods if "optifine" in m["file"].lower() or "optifine" in {i.lower() for i in m["ids"]}), None)
    other = next((m for m in mods if {i.lower() for i in m["ids"]} & {"sodium", "iris", "embeddium", "rubidium", "oculus"}), None)
    if optifine and other:
        add("optifine", "warn", "OptiFine конфликтует с другими модами графики", "OptiFine conflicts with other graphics mods",
            "%s и %s вместе обычно приводят к вылетам. Оставь что-то одно." % (optifine["file"], other["file"]),
            "%s and %s together usually crash the game. Keep only one." % (optifine["file"], other["file"]),
            [_f("mod_off", T(lang, "Отключить OptiFine", "Disable OptiFine"), file=optifine["file"])])
    parts = list((gdir / "mods").glob("*.part")) if (gdir / "mods").exists() else []
    if parts:
        add("parts", "warn", "Недокачанные файлы в папке модов", "Incomplete downloads in the mods folder",
            "Найдено файлов .part: %d. Они остались от прерванной загрузки." % len(parts),
            ".part files found: %d. They are leftovers of an interrupted download." % len(parts),
            [_f("rm_part", T(lang, "Удалить", "Delete"))])

    # ---------- логи ----------
    crash, latest, cons = read_logs(gdir, console)
    text = "\n".join([crash, latest, cons] + ([extra_text] if extra_text else []))
    had_logs = bool(text.strip())
    log_found = False

    def lf():
        nonlocal log_found
        log_found = True

    if re.search(r"InvalidPathException|Malformed input or input contains unmappable|MalformedInputException|UnmappableCharacterException", text):
        lf()
        add("log_cyr", "error", "Русские буквы в пути или названии файла", "Non-Latin letters in a path or file name",
            "Java не смогла прочитать путь или имя файла с нелатинскими буквами. Переименуй такие файлы (кнопка ниже), а ник и путь к папке сделай из латиницы.",
            "Java could not read a path or file name with non-Latin letters. Rename such files (button below) and keep the nickname and folder path Latin.",
            [_f("ascii_mods", T(lang, "Переименовать моды латиницей", "Rename mods with Latin letters"))] if bad_mods else [])
    if "UnsupportedClassVersionError" in text:
        lf()
        m = re.search(r"class file version (\d+)\.\d+.*?up to (\d+)\.\d+", text, re.S)
        need_j = int(m.group(1)) - 44 if m else need
        have_j = int(m.group(2)) - 44 if m else None
        add("log_java", "error", "Неподходящая версия Java", "Wrong Java version",
            "Игре или моду нужна Java %d%s." % (need_j, ", а запущена Java %d" % have_j if have_j else ""),
            "The game or a mod needs Java %d%s." % (need_j, ", but Java %d is running" % have_j if have_j else ""),
            [_f("java_auto", T(lang, "Использовать Java автоматически", "Use Java automatically")),
             _f("open_url", T(lang, "Скачать Java", "Get Java"), url="https://adoptium.net/")])
    if re.search(r"Could not reserve enough space|Invalid maximum heap size|exceeds the maximum representable size", text):
        lf()
        safe = max(2, min(4, int((ram_gb or 8) * 0.5)))
        add("log_heap", "error", "Памяти выделено больше, чем доступно", "More memory requested than available",
            "Java не смогла зарезервировать столько памяти. Уменьши значение.",
            "Java could not reserve that much memory. Lower the value.",
            [_f("ram_set", T(lang, "Поставить %d ГБ" % safe, "Set %d GB" % safe), gb=safe)])
    if re.search(r"OutOfMemoryError(?!.*native thread)|GC overhead limit", text) and "Could not reserve enough space" not in text:
        lf()
        cap = int((ram_gb or 16) * 0.75)
        new = min(max(ram + 2, _rec_ram(n) if loader != "Vanilla" else 0), cap)
        fixes = [_f("ram_set", T(lang, "Поставить %d ГБ" % new, "Set %d GB" % new), gb=new)] if new > ram else []
        add("log_oom", "error", "Не хватило оперативной памяти", "Out of memory",
            "Сейчас выделено %d ГБ. %s" % (ram, "Увеличь память." if fixes else "Это уже предел для твоего ПК: убери часть модов или шейдеры."),
            "Currently %d GB is allocated. %s" % (ram, "Increase it." if fixes else "That is the limit for your PC: remove some mods or shaders."),
            fixes)
    # Fabric Loader: список проблем
    for mm in re.finditer(r"Mod '([^']+)' \(([^)]+)\)[^\n]*? requires (?:any version|version [^\n]*?) of (?:mod )?'([^']+)' \(([^)]+)\)(, which is missing!|, but only the wrong version is present: ([^\n!]+)!?)", text):
        lf()
        owner_n, owner_id, dep_n, dep_id, tail, have = mm.groups()
        if "missing" in tail:
            if dep_id in enabled_ids:
                continue
            q = "fabric api" if dep_id.startswith("fabric") else dep_n
            add("log_dep_" + dep_id, "error", "Не хватает мода «%s»" % dep_n, "Missing mod “%s”" % dep_n,
                "Его требует «%s»." % owner_n, "Required by “%s”." % owner_n,
                [_f("find_mod", T(lang, "Найти и установить", "Find and install"), query=q)])
        elif dep_id == "minecraft":
            f = _find_file(mods, owner_id)
            add("log_mcver_" + owner_id, "error", "Мод не для этой версии игры", "Mod is not for this game version",
                "«%s» не подходит к Minecraft %s." % (owner_n, have.strip()), "“%s” does not support Minecraft %s." % (owner_n, have.strip()),
                ([_f("mod_off", T(lang, "Отключить мод", "Disable mod"), file=f["file"])] if f else []) +
                [_f("find_mod", T(lang, "Найти нужную версию", "Find the right version"), query=owner_n)])
        elif dep_id in ("java",):
            add("log_javaver", "error", "Нужна другая версия Java", "Another Java version is needed",
                "«%s» требует другую Java (сейчас %s)." % (owner_n, have.strip()), "“%s” needs another Java (now %s)." % (owner_n, have.strip()),
                [_f("java_auto", T(lang, "Использовать Java автоматически", "Use Java automatically"))])
        else:
            f = _find_file(mods, dep_id)
            add("log_depver_" + dep_id, "error", "Версия мода «%s» не подходит" % dep_n, "Version of “%s” does not fit" % dep_n,
                "«%s» требует другую версию (сейчас %s). Обнови «%s»." % (owner_n, have.strip(), dep_n),
                "“%s” needs another version (now %s). Update “%s”." % (owner_n, have.strip(), dep_n),
                [_f("find_mod", T(lang, "Найти обновление", "Find an update"), query=dep_n)])
    for mm in re.finditer(r"Mod '([^']+)' \(([^)]+)\)[^\n]*? (?:is incompatible with|conflicts with|breaks) (?:mod )?'([^']+)' \(([^)]+)\)", text):
        lf()
        a, aid, b, bid = mm.groups()
        fa, fb = _find_file(mods, aid), _find_file(mods, bid)
        add("log_conf_%s_%s" % (aid, bid), "error", "Конфликт модов", "Mod conflict",
            "«%s» несовместим с «%s». Оставь один из них." % (a, b), "“%s” is incompatible with “%s”. Keep only one of them." % (a, b),
            [_f("mod_off", T(lang, "Отключить «%s»" % x[0], "Disable “%s”" % x[0]), file=x[1]["file"]) for x in ((a, fa), (b, fb)) if x[1]])
    # Forge
    for mm in re.finditer(r"Mod ID: '([^']+)', Requested by: '([^']+)'(?:, Expected range: '([^']*)', Actual version: '([^']*)')?", text):
        lf()
        dep, owner, rng, act = mm.groups()
        if dep in BUILTIN_IDS or (dep in enabled_ids and (not act or act != "[MISSING]")):
            if not (dep in BUILTIN_IDS and act and act != "[MISSING]"):
                continue
        if act == "[MISSING]" or act is None:
            add("log_fdep_" + dep, "error", "Не хватает мода «%s»" % dep, "Missing mod “%s”" % dep,
                "Его требует «%s»." % owner, "Required by “%s”." % owner,
                [_f("find_mod", T(lang, "Найти и установить", "Find and install"), query=dep.replace("_", " "))])
        else:
            add("log_fver_" + dep, "error", "Версия «%s» не подходит" % dep, "Version of “%s” does not fit" % dep,
                "«%s» требует %s, а стоит %s." % (owner, rng, act), "“%s” needs %s, but %s is installed." % (owner, rng, act),
                [_f("find_mod", T(lang, "Найти обновление", "Find an update"), query=dep.replace("_", " "))])
    for mm in re.finditer(r"\(([\w\-.]+)\) has failed to load correctly", text):
        lf()
        f = _find_file(mods, mm.group(1))
        add("log_failload_" + mm.group(1), "error", "Мод не смог загрузиться", "A mod failed to load",
            "Загрузка «%s» завершилась ошибкой. Скорее всего, он устарел или конфликтует с другим модом." % mm.group(1),
            "“%s” failed to load. It is probably outdated or conflicts with another mod." % mm.group(1),
            ([_f("mod_off", T(lang, "Отключить мод", "Disable mod"), file=f["file"])] if f else []))
    # Mixin
    mix = re.search(r"Mixin apply for mod ([\w\-.]+) failed", text) or re.search(r"from mod ([\w\-.]+)", text) or \
        (re.search(r"([\w\-.]+)\.mixins?\.json", text) if re.search(r"Mixin(ApplyError|TransformerError)|InvalidMixinException|Mixin apply failed", text) else None)
    if re.search(r"MixinApplyError|MixinTransformerError|InvalidMixinException|Mixin apply failed", text):
        lf()
        hint = mix.group(1) if mix else ""
        f = _find_file(mods, hint)
        add("log_mixin", "error", "Моды несовместимы друг с другом (Mixin)", "Mods are incompatible (Mixin)",
            ("Вероятный виновник: %s. " % hint if hint else "") + "Обнови моды или отключи подозреваемый.",
            ("Likely culprit: %s. " % hint if hint else "") + "Update the mods or disable the suspect.",
            ([_f("mod_off", T(lang, "Отключить %s" % f["file"], "Disable %s" % f["file"]), file=f["file"])] if f else []))
    sus = re.search(r"Suspected Mods?:\s*\n?\s*([^\n]+)", text)
    if sus and "None" not in sus.group(1)[:6]:
        lf()
        mid = re.search(r"\(([\w\-.]+)\)", sus.group(1))
        f = _find_file(mods, mid.group(1)) if mid else None
        add("log_suspect", "warn", "Отчёт о вылете указывает на мод", "The crash report points at a mod",
            "Подозреваемый: %s." % sus.group(1).strip()[:120], "Suspect: %s." % sus.group(1).strip()[:120],
            ([_f("mod_off", T(lang, "Отключить %s" % f["file"], "Disable %s" % f["file"]), file=f["file"])] if f else []))
    # библиотеки
    for needle, name, query, only in LIBS:
        if needle in text and re.search(r"NoClassDefFoundError|ClassNotFoundException|NoSuchMethodError|NoSuchFieldError|AbstractMethodError|IncompatibleClassChangeError", text):
            if only and loader not in only:
                continue
            lf()
            if any(name.lower().split()[0] in (i.lower()) for i in enabled_ids):
                add("lib_" + query, "warn", "Библиотека «%s» устарела" % name, "Library “%s” is outdated" % name,
                    "Она установлена, но не подходит по версии. Обнови её и моды, которые от неё зависят.",
                    "It is installed, but its version does not fit. Update it and the mods that depend on it.",
                    [_f("find_mod", T(lang, "Найти обновление", "Find an update"), query=query)])
            else:
                add("lib_" + query, "error", "Не хватает библиотеки «%s»" % name, "Missing library “%s”" % name,
                    "Какому-то моду она нужна, но её нет в сборке.", "A mod needs it, but it is not in the profile.",
                    [_f("find_mod", T(lang, "Найти и установить", "Find and install"), query=query)])
            break
    if sys.platform == "darwin" and re.search(r"UnsatisfiedLinkError|liblwjgl[\w.]*dylib|no lwjgl", text):
        lf()
        add("log_mac_native", "error", "Нет нативных библиотек для этого Mac", "Missing native libraries for this Mac",
            "Игра не нашла библиотеки LWJGL под твой процессор. На чипах Apple работают версии 1.19 и новее, для старых нужна Java для Intel (x64).",
            "The game could not find LWJGL libraries for your CPU. Apple-silicon Macs run 1.19 and newer; older versions need an Intel (x64) Java.")
    # видеодрайвер
    if re.search(r"EXCEPTION_ACCESS_VIOLATION|Pixel format not accelerated|GLFW error|does not appear to support OpenGL|Failed to create window", text):
        lf()
        v = "nvidia" if re.search(r"nvoglv|nvlddmkm|nvd3dum", text, re.I) else "amd" if re.search(r"atio6axx|atioglxx|amdxx", text, re.I) else \
            "intel" if re.search(r"ig\w*icd|igdgmm|igd\w+\.dll", text, re.I) else None
        fx = [_f("open_url", T(lang, "Драйвер %s" % GPU_PAGES[v][0], "%s driver" % GPU_PAGES[v][0]), url=GPU_PAGES[v][1])] if v else \
             [_f("open_url", T(lang, "Драйвер %s" % GPU_PAGES[k][0], "%s driver" % GPU_PAGES[k][0]), url=GPU_PAGES[k][1]) for k in GPU_PAGES]
        add("log_gpu", "error", "Сбой графического драйвера", "Graphics driver failure",
            "Обнови драйвер видеокарты и перезагрузи ПК. Если игра идёт на встроенной графике, переключи её на дискретную.",
            "Update the graphics driver and restart the PC. If the game runs on integrated graphics, switch it to the discrete GPU.", fx)
    if re.search(r"Failed to compile shader|Shader program|Failed to load shaderpack", text, re.I):
        lf()
        add("log_shader", "warn", "Ошибка шейдеров", "Shader error",
            "Шейдерпак не подходит этой видеокарте или версии игры. Отключи шейдеры в настройках видео.",
            "The shader pack does not fit this GPU or game version. Turn shaders off in video settings.",
            [_f("view", T(lang, "Открыть шейдеры", "Open shaders"), view="mods", kind="shader")])
    if re.search(r"Failed to load level|Exception reading .*\.mca|Failed to read region|Unable to read chunk", text):
        lf()
        add("log_world", "error", "Повреждён мир", "World is corrupted",
            "Игра не смогла прочитать файлы мира. Восстанови мир из резервной копии.",
            "The game could not read the world files. Restore the world from a backup.",
            [_f("view", T(lang, "Открыть резервные копии", "Open backups"), view="mods", mview="worlds")])
    if re.search(r"Invalid session|Failed to verify username|Not authenticated with Minecraft\.net|Bad login|Authentication servers are down", text):
        lf()
        add("log_auth", "warn", "Проблема со входом в аккаунт", "Account sign-in problem",
            "Сервер не принял сессию. Войди в аккаунт заново или переключись на офлайн.",
            "The server rejected the session. Sign in again or switch to offline.",
            [_f("view", T(lang, "Открыть настройки", "Open settings"), view="set")])
    if re.search(r"There is not enough space on the disk|No space left on device", text):
        lf()
        add("log_disk", "error", "Закончилось место на диске", "Disk is full",
            "Освободи место на диске, где лежит папка .prismora, и запусти игру снова.",
            "Free up space on the drive that holds the .prismora folder and start the game again.")
    if re.search(r"BindException: Address already in use", text):
        lf()
        add("log_port", "warn", "Порт уже занят", "Port already in use",
            "Другая копия игры или сервера уже использует этот порт. Закрой её и повтори.",
            "Another game or server instance already uses this port. Close it and try again.")
    if re.search(r"unable to create native thread", text):
        lf()
        add("log_threads", "warn", "Не удалось создать поток", "Could not create a native thread",
            "Обычно это значит, что выделено слишком много памяти или в системе не хватает ресурсов. Закрой лишние программы и уменьши память.",
            "This usually means too much memory is allocated or the system is short on resources. Close other programs and lower the memory.")
    if re.search(r"Exit code[: ]+-?(1073740791|1073740940|805306369)|0xC0000409|0xC0000374", text):
        lf()
        add("log_overlay", "warn", "Жёсткий сбой процесса игры", "Hard crash of the game process",
            "Часто его вызывают оверлеи (Discord, MSI Afterburner, оверлей видеокарты) и антивирусы. Отключи их и проверь драйвер видеокарты.",
            "Often caused by overlays (Discord, MSI Afterburner, GPU overlay) and antivirus. Turn them off and check the GPU driver.")

    # ---------- итоги ----------
    if had_logs and not log_found and crash:
        cause = ""
        for ln in reversed(crash.split("\n")):
            if ln.startswith("Caused by:"):
                cause = ln[10:].strip()[:160]
                break
        desc = re.search(r"Description:\s*([^\n]+)", crash)
        add("log_unknown", "info", "Причина вылета не распознана", "Crash cause not recognised",
            "Banana ID не знает этой ошибки." + ((" Последняя причина в отчёте: %s." % cause) if cause else "") + ((" Описание: %s." % desc.group(1).strip()[:100]) if desc and not cause else "") +
            " Скопируй отчёт и покажи его тому, кто разбирается.",
            "Banana ID does not know this error." + ((" Root cause in the report: %s." % cause) if cause else "") +
            " Copy the report and show it to someone who can read it.")
    if not had_logs:
        add("nologs", "info", "Логов пока нет", "No logs yet",
            "Запусти игру один раз: после запуска или вылета Banana ID разберёт лог. Проверка сборки выше уже выполнена.",
            "Start the game once: after a launch or a crash Banana ID will analyse the log. The profile check above is already done.")
    F.sort(key=lambda x: SEV_ORDER.get(x["sev"], 9))
    errs = sum(1 for x in F if x["sev"] == "error")
    warns = sum(1 for x in F if x["sev"] == "warn")
    if not errs and not warns:
        F.insert(0, {"id": "ok", "sev": "ok", "title": T(lang, "Проблем не найдено", "No problems found"),
                     "text": T(lang, "Java, память и моды в порядке.",
                               "Java, memory and mods look fine."), "fixes": []})
    return {"findings": F, "summary": {"errors": errs, "warnings": warns, "mods": n, "java": need, "ram": ram, "time": int(time.time())},
            "had_logs": had_logs}
