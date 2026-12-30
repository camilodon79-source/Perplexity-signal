import asyncio, logging, math, os, time

from . import engine, store
from .broker import broker, categorize, ticks_raw

log = logging.getLogger("dx")
SENS = {"strict": 75, "normal": 68, "large": 62}
MIN_PAYOUT = int(os.getenv("MIN_PAYOUT", "70"))
MANUAL_MIN = int(os.getenv("MANUAL_MIN_RELIABILITY", "60"))
MG_MIN = int(os.getenv("MG_MIN_RELIABILITY", "65"))
TFS = {"5s": 5, "15s": 15, "30s": 30, "1m": 60, "2m": 120, "5m": 300}

radar = {"enabled": True, "phase": "idle", "message": "Démarrage…", "scanned": 0, "total": 0, "signal_id": None, "diag": {}}
mg_busy = set()
_tasks = set()


def settings():
    return {"mg_level": int(store.get_setting("mg_level", 0)), "stake": float(store.get_setting("stake", 1)),
            "sens": store.get_setting("sens", "normal"), "delay": int(store.get_setting("delay", 0)),
            "cats": [c for c in store.get_setting("cats", "").split("|") if c]}


def chain_busy():
    return bool(mg_busy) or store.pending_mg_radar() > 0


def solid_str(series, direction, level):
    if not level:
        return ""
    return ",".join("1" if x else "0" for x in engine.stress(series, direction, level, MG_MIN))


async def series(sym, tf):
    cs = await broker.candles(sym, tf, min(100, 19000 // tf))
    t0 = time.time()
    cur = (int(t0) // tf) * tf
    closed = [c for c in cs if c["t"] < cur]
    if len(closed) < 40 or closed[-1]["t"] < cur - 2 * tf:
        raise RuntimeError("Données réelles insuffisantes pour ce marché")
    p = None
    if t0 - cur >= 2:
        try:
            p = await broker.partial(sym, cur)
        except Exception:
            p = None
    return closed + [p] if p else closed


async def cycle(entry):
    if chain_busy():
        radar.update(phase="idle", message="Série martingale en cours — pas de nouveau signal")
        return
    cfg = settings()
    mrel = SENS.get(cfg["sens"], 68)
    start = entry - 60
    syms = [s for s, p in broker.payouts.items() if p >= MIN_PAYOUT and (not cfg["cats"] or categorize(s) in cfg["cats"])]
    syms.sort(key=lambda s: -broker.payouts[s])
    diag = {"time": int(time.time()), "entry": entry, "total": len(broker.payouts), "eligible": len(syms), "scanned": 0,
            "short": 0, "stale": 0, "analyzed": 0, "nodir": 0, "cands": 0, "min_rel": mrel, "best": [], "error": None, "result": ""}
    radar["diag"] = diag
    radar.update(phase="scan", message="Scan des marchés OTC…", scanned=0, total=len(syms))
    cand, seen = [], []
    for i in range(0, len(syms), 10):
        if entry - time.time() < 22:
            break
        chunk = syms[i:i + 10]
        try:
            data = await broker.candles_many(chunk, 60, 60)
        except Exception as e:
            diag["error"] = str(e) or type(e).__name__
            break
        for s in chunk:
            cs = [c for c in (data.get(s) or []) if c["t"] < start]
            if len(cs) < 40:
                diag["short"] += 1
                continue
            if cs[-1]["t"] < start - 60:
                diag["stale"] += 1
                continue
            r = engine.analyze(cs)
            diag["analyzed"] += 1
            if not r or not r["direction"]:
                diag["nodir"] += 1
                continue
            seen.append((r["reliability"], broker.label(s), r["direction"]))
            if r["reliability"] >= mrel - 10:
                cand.append((r["reliability"], s, r, cs))
        diag["scanned"] = min(i + 10, len(syms))
        radar["scanned"] = diag["scanned"]
    seen.sort(reverse=True)
    diag["best"] = [{"name": n, "rel": rl, "dir": d} for rl, n, d in seen[:3]]
    diag["cands"] = len(cand)
    cand.sort(key=lambda x: -x[0])
    radar.update(phase="confirm", message="Confirmation des meilleurs marchés…")
    final = []
    for _, s, r, cs in cand[:4]:
        if entry - time.time() < 20:
            break
        try:
            p = await broker.partial(s, start)
        except Exception:
            p = None
        strict = 0 if p else 5
        ser = cs + [p] if p else cs
        r2 = engine.analyze(ser) if p else r
        if r2 and r2["direction"] == r["direction"] and r2["reliability"] - strict >= mrel:
            final.append((r2["reliability"] - strict, s, r2, ser))
    if not final:
        if diag["error"] and not cand:
            msg = "Erreur de données : " + diag["error"]
        else:
            msg = "Aucune bonne position — aucun signal envoyé"
            if diag["best"]:
                msg += f" (meilleur : {diag['best'][0]['name']} {diag['best'][0]['rel']} %, seuil {mrel} %)"
        diag["result"] = msg
        radar.update(phase="idle", message=msg)
        return
    rel, s, r, ser = max(final, key=lambda x: x[0])
    await asyncio.sleep(max(0, entry - 19 - time.time()))
    if entry - time.time() < 15 or not broker.status()["ok"]:
        diag["result"] = "Signal annulé (délai ou connexion)"
        radar.update(phase="idle", message=diag["result"])
        return
    if chain_busy():
        radar.update(phase="idle", message="Série martingale en cours — pas de nouveau signal")
        return
    st = settings()
    sid = store.add("radar", s, broker.label(s), categorize(s), r["direction"], 60, entry, rel, r["reasons"],
                    mg_max=st["mg_level"], stake=st["stake"], payout=broker.payouts.get(s, 0),
                    solid=solid_str(ser, r["direction"], st["mg_level"]))
    diag["result"] = "Signal envoyé : " + broker.label(s)
    radar.update(phase="signal", signal_id=sid, message="Signal envoyé")


async def radar_loop():
    last = 0
    while True:
        await asyncio.sleep(0.5)
        try:
            now = time.time()
            entry = (int(now) // 60 + 1) * 60
            rem = entry - now
            if not radar["enabled"]:
                radar.update(phase="off", message="Radar désactivé")
                continue
            st = broker.status()
            if not st["ok"]:
                radar.update(phase="error", message=st["message"] or "Connexion perdue")
                continue
            if entry == last:
                continue
            if rem > 55:
                radar.update(phase="idle", message="Prochain scan dans quelques secondes", scanned=0)
                continue
            last = entry
            if rem < 30:
                radar.update(phase="idle", message="Cycle manqué, attente du suivant")
                continue
            await cycle(entry)
        except Exception as e:
            log.exception("radar")
            radar.update(phase="error", message=f"Erreur radar : {e}")
            await asyncio.sleep(2)


async def mg_step(prev):
    pid = prev["parent_id"] or prev["id"]
    level = prev["level"] + 1
    tf = prev["tf"]
    sym, d = prev["symbol"], prev["direction"]
    try:
        now = time.time()
        lead = 8 if tf < 30 else (10 if tf == 30 else 20)
        entry = math.ceil((now + lead) / tf) * tf
        await asyncio.sleep(max(0, entry - 18 - now))
        ok, r, reasons = False, None, []
        try:
            if not broker.status()["ok"]:
                raise RuntimeError("connexion perdue")
            ser = await series(sym, tf)
            r = engine.analyze(ser)
            if r and r["direction"] == d and r["reliability"] >= MG_MIN:
                ok, reasons = True, r["reasons"]
            else:
                reasons = ["Le marché a tourné ou la confluence a disparu"]
        except Exception as e:
            reasons = [f"Analyse impossible : {e}"]
        if ok and entry - time.time() < 2:
            ok, reasons = False, ["Délai trop court avant la bougie suivante"]
        rows = store.chain(pid)
        base = rows[0]["stake"]
        lost = sum(x["stake"] for x in rows if x["result"] == "LOSS")
        payout = broker.payouts.get(sym) or prev["payout"] or 0
        stake = round((lost + base) / (payout / 100), 2) if payout else 0.0
        rel = r["reliability"] if r else 0
        if ok:
            nid = store.add(prev["mode"], sym, prev["name"], prev["category"], d, tf, entry, rel, reasons,
                            parent_id=pid, level=level, mg_max=prev["mg_max"], stake=stake, payout=payout)
            msg = f"Entre MG{level}"
        else:
            nid = store.add(prev["mode"], sym, prev["name"], prev["category"], d, tf, int(time.time()), rel, reasons,
                            parent_id=pid, level=level, mg_max=prev["mg_max"], result="STOP")
            msg = "Stop, pas de martingale"
        if prev["mode"] == "radar":
            radar.update(phase="signal", signal_id=nid, message=msg)
    except Exception:
        log.exception("mg_step")
    finally:
        mg_busy.discard(pid)


async def settle(r):
    d = settings()["delay"]
    entry, exp = r["entry_ts"] + d, r["entry_ts"] + r["tf"] + d
    now = time.time()
    if now < exp + 3:
        return None
    try:
        tk = await ticks_raw(r["symbol"], int(now - entry) + 8)
        before = [p for t, p in tk if entry - 3 <= t <= entry]
        after = [p for t, p in tk if entry < t <= entry + 3]
        op = before[-1] if before else (after[0] if after else None)
        end = [p for t, p in tk if exp - 3 <= t <= exp]
        if op is not None and end:
            return op, end[-1], "ticks"
    except Exception:
        pass
    if now < exp + 15:
        return None
    if d:
        return "none"
    cs = await broker.candles(r["symbol"], r["tf"], 8)
    c = next((x for x in cs if x["t"] == entry), None)
    return (c["o"], c["c"], "bougie") if c else "none"


async def verify_loop():
    while True:
        await asyncio.sleep(1)
        try:
            if not broker.status()["ok"]:
                continue
            for r in store.due(time.time()):
                try:
                    out = await settle(r)
                    if out is None:
                        continue
                    if out == "none":
                        store.bump(r["id"])
                        if time.time() > r["entry_ts"] + r["tf"] + 180:
                            store.resolve(r["id"], "ANNULE")
                        continue
                    o, cl, src = out
                    res = "DRAW" if cl == o else ("WIN" if (cl > o) == (r["direction"] == "BUY") else "LOSS")
                    store.resolve(r["id"], res, o, cl, src)
                    if res == "LOSS" and r["level"] < r["mg_max"]:
                        mg_busy.add(r["parent_id"] or r["id"])
                        if r["mode"] == "radar":
                            radar.update(message=f"Perte — réanalyse pour MG{r['level'] + 1}…")
                        t = asyncio.create_task(mg_step(r))
                        _tasks.add(t)
                        t.add_done_callback(_tasks.discard)
                except Exception:
                    log.exception("verify")
        except Exception:
            log.exception("verify loop")


async def manual(symbol, tf_key):
    tf = TFS.get(tf_key)
    if not tf:
        raise ValueError("Timeframe invalide")
    if symbol not in broker.payouts:
        raise ValueError("Marché indisponible")
    st = broker.status()
    if not st["ok"]:
        raise RuntimeError(st["message"] or "Connexion perdue")
    ser = await series(symbol, tf)
    r = engine.analyze(ser)
    now = time.time()
    entry = (int(now) // tf + 1) * tf
    if entry - now < 1.0:
        entry += tf
    base = {"symbol": symbol, "name": broker.label(symbol), "category": categorize(symbol), "tf": tf, "entry_ts": entry, "now": now}
    if not r or not r["direction"] or r["reliability"] < MANUAL_MIN:
        return {**base, "direction": None, "reliability": r["reliability"] if r else 0,
                "reasons": r["reasons"] if r else ["Données insuffisantes"],
                "message": "Pas de position claire sur cette bougie"}
    cfg = settings()
    sid = store.add("manual", symbol, base["name"], base["category"], r["direction"], tf, entry, r["reliability"], r["reasons"],
                    mg_max=cfg["mg_level"], stake=cfg["stake"], payout=broker.payouts.get(symbol, 0),
                    solid=solid_str(ser, r["direction"], cfg["mg_level"]))
    row = store.get(sid)
    row["now"] = now
    return row
