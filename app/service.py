import asyncio, logging, os, time

from . import engine, store
from .broker import broker, categorize

log = logging.getLogger("dx")
MIN_REL = int(os.getenv("RADAR_MIN_RELIABILITY", "75"))
MIN_PAYOUT = int(os.getenv("MIN_PAYOUT", "80"))
MANUAL_MIN = int(os.getenv("MANUAL_MIN_RELIABILITY", "60"))
TFS = {"5s": 5, "15s": 15, "30s": 30, "1m": 60, "2m": 120, "5m": 300}

radar = {"enabled": True, "phase": "idle", "message": "Démarrage…", "scanned": 0, "total": 0, "signal_id": None}


async def cycle(entry):
    start = entry - 60
    syms = sorted([s for s, p in broker.payouts.items() if p >= MIN_PAYOUT], key=lambda s: -broker.payouts[s])
    radar.update(phase="scan", message="Scan des marchés OTC…", scanned=0, total=len(syms))
    cand = []
    for i in range(0, len(syms), 10):
        if entry - time.time() < 24:
            break
        data = await broker.candles_many(syms[i:i + 10], 60, 60)
        for s, cs in data.items():
            cs = [c for c in cs if c["t"] < start]
            if len(cs) < 40 or cs[-1]["t"] < start - 60:
                continue
            r = engine.analyze(cs)
            if r and r["direction"] and r["reliability"] >= MIN_REL - 12:
                cand.append((r["reliability"], s, r, cs))
        radar["scanned"] = min(i + 10, len(syms))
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
        r2 = engine.analyze(cs + [p]) if p else r
        if r2 and r2["direction"] == r["direction"] and r2["reliability"] - strict >= MIN_REL:
            final.append((r2["reliability"] - strict, s, r2))
    if not final:
        radar.update(phase="idle", message="Aucune bonne position — aucun signal envoyé")
        return
    rel, s, r = max(final, key=lambda x: x[0])
    await asyncio.sleep(max(0, entry - 19 - time.time()))
    if entry - time.time() < 15 or not broker.status()["ok"]:
        radar.update(phase="idle", message="Signal annulé (délai ou connexion)")
        return
    sid = store.add("radar", s, broker.label(s), categorize(s), r["direction"], 60, entry, rel, r["reasons"])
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
            if rem > 45:
                radar.update(phase="idle", message="Prochain scan dans quelques secondes", scanned=0)
                continue
            last = entry
            if rem < 26:
                radar.update(phase="idle", message="Cycle manqué, attente du suivant")
                continue
            await cycle(entry)
        except Exception as e:
            log.exception("radar")
            radar.update(phase="error", message=f"Erreur radar : {e}")
            await asyncio.sleep(2)


async def verify_loop():
    while True:
        await asyncio.sleep(2)
        try:
            if not broker.status()["ok"]:
                continue
            for r in store.due(time.time()):
                try:
                    cs = await broker.candles(r["symbol"], r["tf"], 8)
                    c = next((x for x in cs if x["t"] == r["entry_ts"]), None)
                    if c is None:
                        store.bump(r["id"])
                        if time.time() > r["entry_ts"] + r["tf"] + 180:
                            store.resolve(r["id"], "ANNULE")
                        continue
                    o, cl = c["o"], c["c"]
                    res = "DRAW" if cl == o else ("WIN" if (cl > o) == (r["direction"] == "BUY") else "LOSS")
                    store.resolve(r["id"], res, o, cl)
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
    cs = await broker.candles(symbol, tf, min(100, 19000 // tf))
    t0 = time.time()
    cur = (int(t0) // tf) * tf
    closed = [c for c in cs if c["t"] < cur]
    if len(closed) < 40 or closed[-1]["t"] < cur - 2 * tf:
        raise RuntimeError("Données réelles insuffisantes pour ce marché")
    p = None
    if t0 - cur >= 2:
        try:
            p = await broker.partial(symbol, cur)
        except Exception:
            p = None
    r = engine.analyze(closed + [p] if p else closed)
    now = time.time()
    entry = (int(now) // tf + 1) * tf
    if entry - now < 1.0:
        entry += tf
    base = {"symbol": symbol, "name": broker.label(symbol), "category": categorize(symbol), "tf": tf, "entry_ts": entry, "now": now}
    if not r or not r["direction"] or r["reliability"] < MANUAL_MIN:
        return {**base, "direction": None, "reliability": r["reliability"] if r else 0,
                "reasons": r["reasons"] if r else ["Données insuffisantes"],
                "message": "Pas de position claire sur cette bougie"}
    sid = store.add("manual", symbol, base["name"], base["category"], r["direction"], tf, entry, r["reliability"], r["reasons"])
    return {**base, "id": sid, "direction": r["direction"], "reliability": r["reliability"], "reasons": r["reasons"], "result": "PENDING"}
