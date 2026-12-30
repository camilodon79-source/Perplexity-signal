import os, sqlite3, threading, time

DB_PATH = os.getenv("DB_PATH", "data/history.db")
os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
_db = sqlite3.connect(DB_PATH, check_same_thread=False)
_db.row_factory = sqlite3.Row
_lock = threading.Lock()
_db.execute("""CREATE TABLE IF NOT EXISTS signals(
 id INTEGER PRIMARY KEY AUTOINCREMENT, mode TEXT, symbol TEXT, name TEXT, category TEXT,
 direction TEXT, tf INTEGER, entry_ts INTEGER, created_ts INTEGER, reliability INTEGER,
 reasons TEXT, entry_price REAL, close_price REAL, result TEXT DEFAULT 'PENDING', tries INTEGER DEFAULT 0)""")
_db.commit()


def _q(sql, args=(), commit=False):
    with _lock:
        cur = _db.execute(sql, args)
        rows = cur.fetchall()
        if commit:
            _db.commit()
        return rows, cur.lastrowid


def add(mode, sym, name, cat, direction, tf, entry_ts, rel, reasons):
    _, i = _q("INSERT INTO signals(mode,symbol,name,category,direction,tf,entry_ts,created_ts,reliability,reasons) VALUES(?,?,?,?,?,?,?,?,?,?)",
              (mode, sym, name, cat, direction, tf, int(entry_ts), int(time.time()), int(rel), " | ".join(reasons)), True)
    return i


def get(i):
    rows, _ = _q("SELECT * FROM signals WHERE id=?", (i,))
    return dict(rows[0]) if rows else None


def due(now):
    rows, _ = _q("SELECT * FROM signals WHERE result='PENDING' AND entry_ts+tf+4<=?", (int(now),))
    return [dict(r) for r in rows]


def resolve(i, res, ep=None, cp=None):
    _q("UPDATE signals SET result=?, entry_price=?, close_price=? WHERE id=?", (res, ep, cp, i), True)


def bump(i):
    _q("UPDATE signals SET tries=tries+1 WHERE id=?", (i,), True)


def history(limit=100, mode=None):
    if mode in ("radar", "manual"):
        rows, _ = _q("SELECT * FROM signals WHERE mode=? ORDER BY id DESC LIMIT ?", (mode, limit))
    else:
        rows, _ = _q("SELECT * FROM signals ORDER BY id DESC LIMIT ?", (limit,))
    return [dict(r) for r in rows]


def _agg(rs):
    w = sum(1 for r in rs if r["result"] == "WIN")
    l = sum(1 for r in rs if r["result"] == "LOSS")
    d = sum(1 for r in rs if r["result"] == "DRAW")
    n = w + l
    return {"wins": w, "losses": l, "draws": d, "rate": round(100 * w / n, 1) if n else None}


def stats():
    rows, _ = _q("SELECT mode,result,reliability FROM signals WHERE result IN ('WIN','LOSS','DRAW')")
    rows = [dict(r) for r in rows]
    out = {"all": _agg(rows), "radar": _agg([r for r in rows if r["mode"] == "radar"]),
           "manual": _agg([r for r in rows if r["mode"] == "manual"])}
    out["buckets"] = {
        "<75": _agg([r for r in rows if r["reliability"] < 75]),
        "75-84": _agg([r for r in rows if 75 <= r["reliability"] < 85]),
        ">=85": _agg([r for r in rows if r["reliability"] >= 85]),
    }
    pend, _ = _q("SELECT COUNT(*) c FROM signals WHERE result='PENDING'")
    out["pending"] = pend[0]["c"]
    return out
