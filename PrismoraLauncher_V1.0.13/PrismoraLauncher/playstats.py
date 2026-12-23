"""Статистика игры: сессии, время по сборкам, моды. Хранится в stats.json рядом с настройками."""
import hashlib
import json
import os
import time
from datetime import datetime
from pathlib import Path

MAX_SESSIONS = 1000


def _load(path):
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(d, dict):
            d.setdefault("sessions", [])
            d.setdefault("sets", {})
            return d
    except Exception:
        pass
    return {"sessions": [], "sets": {}}


def _save(path, d):
    p = Path(path)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, p)


def add_session(path, name, version, loader, started, secs, mods):
    if secs < 5:
        return
    d = _load(path)
    mods = sorted({str(m)[:40] for m in mods})[:150]
    h = hashlib.sha1("\n".join(mods).encode("utf-8")).hexdigest()[:10]
    d["sets"][h] = mods
    d["sessions"].append({"t": int(started), "s": int(secs), "p": name, "v": version, "l": loader, "m": h})
    d["sessions"] = d["sessions"][-MAX_SESSIONS:]
    used = {x["m"] for x in d["sessions"]}
    d["sets"] = {k: v for k, v in d["sets"].items() if k in used}
    _save(path, d)


def rename_profile(path, old, new):
    d = _load(path)
    for x in d["sessions"]:
        if x["p"] == old:
            x["p"] = new
    _save(path, d)


def summary(path, profiles):
    d = _load(path)
    sets, sess = d["sets"], d["sessions"]
    names = {p["name"]: p for p in profiles}
    per = {}
    for x in sess:
        e = per.setdefault(x["p"], {"secs": 0, "n": 0, "last": 0, "mod_secs": {}, "last_mods": [], "v": x["v"], "l": x["l"]})
        e["secs"] += x["s"]
        e["n"] += 1
        if x["t"] >= e["last"]:
            e["last"], e["last_mods"], e["v"], e["l"] = x["t"], sets.get(x["m"], []), x["v"], x["l"]
        for m in sets.get(x["m"], []):
            e["mod_secs"][m] = e["mod_secs"].get(m, 0) + x["s"]
    out = []
    for name in set(names) | set(per):
        pr, e = names.get(name, {}), per.get(name, {})
        total = max(int(pr.get("play", 0) or 0), e.get("secs", 0))
        if total <= 0 and not e:
            continue
        top = sorted(e.get("mod_secs", {}).items(), key=lambda kv: -kv[1])[:12]
        out.append({"name": name, "deleted": name not in names, "version": pr.get("version") or e.get("v", ""),
                    "loader": pr.get("loader") or e.get("l", ""), "secs": total, "sessions": e.get("n", 0),
                    "last": max(int(pr.get("last", 0) or 0), e.get("last", 0)),
                    "last_mods": e.get("last_mods", [])[:150], "top_mods": [[k, v] for k, v in top]})
    out.sort(key=lambda r: -r["secs"])
    today = datetime.now().date()
    days = []
    for i in range(13, -1, -1):
        day = today.fromordinal(today.toordinal() - i)
        s = sum(x["s"] for x in sess if datetime.fromtimestamp(x["t"]).date() == day)
        days.append({"d": day.strftime("%d.%m"), "s": s})
    recent = [{"t": x["t"], "s": x["s"], "p": x["p"], "v": x["v"], "l": x["l"], "mods": len(sets.get(x["m"], []))}
              for x in sess[-8:][::-1]]
    return {"profiles": out, "days": days, "recent": recent,
            "total": sum(r["secs"] for r in out), "sessions": len(sess), "tracked": len(sess) > 0}
