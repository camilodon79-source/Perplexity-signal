import os, sqlite3, threading, time

DB_PATH = os.getenv("DB_PATH", "data/history.db")
os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
_db = sqlite3.connect(DB_PATH, check_same_thread=False)
_db.row_factory = sqlite3.Row
_lock = threading.Lock()
_db.execute("""CREATE TABLE IF NOT EXISTS signals(
 id INTEGER PRIMARY KEY AUTOINCREMENT, mode TEXT, symbol TEXT, name TEXT, category TEXT,
 direction TEXT, tf INTEGER, entry_ts INTEGER, created_ts INTEGER, reliability INTEGER,
 reasons TEXT, entry_price REAL, close_price REAL, result TEXT DEFAULT 'PENDING', tries INTEGER DEFAULT 0,
 parent_id INTEGER, level INTEGER DEFAULT 0, mg_max INTEGER DEFAULT 0, stake REAL DEFAULT 0,
 payout INTEGER DEFAULT 0, solid TEXT DEFAULT '', src TEXT DEFAULT '')""")
for _n, _t in (("parent_id", "INTEGER"), ("level", "INTEGER DEFAULT 0"), ("mg_max", "INTEGER DEFAULT 0"),
               ("stake", "REAL DEFAULT 0"), ("payout", "INTEGER DEFAULT 0"), ("solid", "TEXT DEFAULT ''"),
               ("src", "TEXT DEFAULT ''")):
    try:
        _db.execute(f"ALTER TABLE signals ADD COLUMN {_n} {_t}")
    except sqlite3.OperationalError:
        pass
_db.execute("CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT)")
_db.commit()


def _q(sql, args=(), commit=False):
    with _lock:
        cur = _db.execute(sql, args)
        rows = cur.fetchall()
        if commit:
            _db.commit()
        return rows, cur.lastrowid


def get_setting(k, default=None):
    rows, _ = _q("SELECT v FROM settings WHERE k=?", (k,))
    return rows[0]["v"] if rows else default


def set_setting(k, v):
    _q("INSERT OR REPLACE INTO settings(k,v) VALUES(?,?)", (k, str(v)), True)


def add(mode, sym, name, cat, direction, tf, entry_ts, rel, reasons, parent_id=None, level=0,
        mg_max=0, stake=0.0, payout=0, solid="", result="PENDING"):
    _, i = _q("""INSERT INTO signals(mode,symbol,name,category,direction,tf,entry_ts,created_ts,reliability,reasons,
                 parent_id,level,mg_max,stake,payout,solid,result) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (mode, sym, name, cat, direction, tf, int(entry_ts), int(time.time()), int(rel), " | ".join(reasons),
               parent_id, level, mg_max, float(stake), int(payout), solid, result), True)
    return i


def get(i):
    rows, _ = _q("SELECT * FROM signals WHERE id=?", (i,))
    return dict(rows[0]) if rows else None


def chain(pid):
    rows, _ = _q("SELECT * FROM signals WHERE id=? OR parent_id=? ORDER BY level, id", (pid, pid))
    return [dict(r) for r in rows]


def pending_mg_radar():
    rows, _ = _q("SELECT COUNT(*) c FROM signals WHERE mode='radar' AND mg_max>0 AND result='PENDING'")
    return rows[0]["c"]


def due(now):
    rows, _ = _q("SELECT * FROM signals WHERE result='PENDING' AND entry_ts+tf+3<=?", (int(now),))
    return [dict(r) for r in rows]


def resolve(i, res, ep=None, cp=None, src=""):
    _q("UPDATE signals SET result=?, entry_price=?, close_price=?, src=? WHERE id=?", (res, ep, cp, src, i), True)


def override(i, res):
    _q("UPDATE signals SET result=?, src='manuel' WHERE id=?", (res, i), True)


def bump(i):
    _q("UPDATE signals SET tries=tries+1 WHERE id=?", (i,), True)


def step_pnl(r):
    st = r.get("stake") or 0
    if r["result"] == "WIN":
        return st * (r.get("payout") or 0) / 100
    if r["result"] == "LOSS":
        return -st
    return 0.0


def outcome(seq):
    for r in seq:
        if r["result"] == "WIN":
            return "WIN_DIRECT" if r["level"] == 0 else f"WIN_MG{r['level']}"
        if r["result"] == "DRAW":
            return "DRAW"
        if r["result"] == "ANNULE":
            return "ANNULE"
        if r["result"] == "STOP":
            return "STOPPED"
        if r["result"] == "PENDING":
            return "PENDING"
    d, last = seq[0], seq[-1]
    if last["level"] >= d["mg_max"] or last.get("src") == "manuel" or time.time() > last["entry_ts"] + last["tf"] + 300:
        return "LOST"
    return "PENDING"


def chains(limit=100, mode=None):
    if mode in ("radar", "manual"):
        rows, _ = _q("SELECT * FROM signals WHERE level=0 AND mode=? ORDER BY id DESC LIMIT ?", (mode, limit))
    else:
        rows, _ = _q("SELECT * FROM signals WHERE level=0 ORDER BY id DESC LIMIT ?", (limit,))
    out = []
    for d in [dict(r) for r in rows]:
        srows, _ = _q("SELECT * FROM signals WHERE parent_id=? ORDER BY level, id", (d["id"],))
        steps = [dict(r) for r in srows]
        seq = [d] + steps
        d["steps"] = steps
        d["outcome"] = outcome(seq)
        d["pnl"] = round(sum(step_pnl(r) for r in seq), 2)
        d["pnl_direct"] = round(step_pnl(d), 2)
        out.append(d)
    return out


def _agg(rs):
    w = sum(1 for r in rs if r["result"] == "WIN")
    l = sum(1 for r in rs if r["result"] == "LOSS")
    d = sum(1 for r in rs if r["result"] == "DRAW")
    n = w + l
    return {"wins": w, "losses": l, "draws": d, "rate": round(100 * w / n, 1) if n else None}


def stats():
    cs = chains(5000)
    direct = [c for c in cs if c["result"] in ("WIN", "LOSS", "DRAW")]
    out = {"direct": _agg(direct),
           "radar": _agg([c for c in direct if c["mode"] == "radar"]),
           "manual": _agg([c for c in direct if c["mode"] == "manual"])}
    mgc = [c for c in cs if c["mg_max"] > 0]
    mw = sum(1 for c in mgc if c["outcome"].startswith("WIN"))
    ml = sum(1 for c in mgc if c["outcome"] == "LOST")
    ms = sum(1 for c in mgc if c["outcome"] == "STOPPED")
    n = mw + ml + ms
    out["mg"] = {"wins": mw, "lost": ml, "stopped": ms, "rate": round(100 * mw / n, 1) if n else None}
    oc = {}
    for c in cs:
        oc[c["outcome"]] = oc.get(c["outcome"], 0) + 1
    out["outcomes"] = oc
    fin = [c for c in cs if c["outcome"] != "PENDING"]
    out["pnl"] = {"with_mg": round(sum(c["pnl"] for c in fin), 2),
                  "direct_only": round(sum(c["pnl_direct"] for c in direct), 2)}
    out["buckets"] = {
        "<75": _agg([c for c in direct if c["reliability"] < 75]),
        "75-84": _agg([c for c in direct if 75 <= c["reliability"] < 85]),
        ">=85": _agg([c for c in direct if c["reliability"] >= 85]),
    }
    out["pending"] = sum(1 for c in cs if c["outcome"] == "PENDING")
    return out


def clear_history():
    _q("DELETE FROM signals", (), True)
