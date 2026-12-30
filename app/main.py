import asyncio, hashlib, hmac, os, time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import service, store
from .broker import broker

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = os.environ.get("SITE_PASSWORD", "")
KEY = (os.environ.get("SESSION_SECRET") or hashlib.sha256(("dx|" + PASSWORD).encode()).hexdigest()).encode()
TTL = 7 * 86400
fails = {}


def sign(exp):
    return f"{exp}.{hmac.new(KEY, str(exp).encode(), hashlib.sha256).hexdigest()}"


def authed(req: Request):
    tok = req.cookies.get("dx", "")
    try:
        exp, sig = tok.split(".", 1)
        return int(exp) > time.time() and hmac.compare_digest(tok, sign(int(exp)))
    except Exception:
        return False


@asynccontextmanager
async def lifespan(app):
    await broker.start()
    tasks = [asyncio.create_task(service.radar_loop()), asyncio.create_task(service.verify_loop())]
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.middleware("http")
async def guard(request: Request, call_next):
    p = request.url.path
    if p.startswith("/api/") and p != "/api/login" and not authed(request):
        return JSONResponse({"error": "auth"}, status_code=401)
    return await call_next(request)


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    page = "index.html" if authed(request) else "login.html"
    return HTMLResponse((ROOT / "static" / page).read_text(encoding="utf-8"))


@app.post("/api/login")
async def login(request: Request):
    ip = request.headers.get("x-forwarded-for", request.client.host if request.client else "?").split(",")[0]
    n, t = fails.get(ip, (0, 0))
    if n >= 8 and time.time() - t < 600:
        raise HTTPException(429, "Trop d'essais, réessaie plus tard")
    body = await request.json()
    if not PASSWORD or not hmac.compare_digest(str(body.get("password", "")), PASSWORD):
        fails[ip] = (n + 1, time.time())
        await asyncio.sleep(1)
        raise HTTPException(403, "Mot de passe incorrect")
    fails.pop(ip, None)
    r = JSONResponse({"ok": True})
    r.set_cookie("dx", sign(int(time.time()) + TTL), max_age=TTL, httponly=True, samesite="lax",
                 secure=request.headers.get("x-forwarded-proto") == "https")
    return r


@app.post("/api/logout")
async def logout():
    r = JSONResponse({"ok": True})
    r.delete_cookie("dx")
    return r


@app.get("/health")
async def health():
    return {"ok": True}


@app.get("/api/status")
async def status():
    return {**broker.status(), "now": time.time()}


@app.get("/api/markets")
async def markets():
    return broker.markets()


@app.get("/api/radar")
async def radar():
    now = time.time()
    sig, ch, busy = None, [], False
    sid = service.radar["signal_id"]
    if sid:
        row = store.get(sid)
        if row:
            pid = row["parent_id"] or row["id"]
            busy = pid in service.mg_busy
            if row["result"] == "PENDING" or busy or now < row["entry_ts"] + row["tf"] + 25:
                sig, ch = row, store.chain(pid)
    rd = service.radar
    return {"enabled": rd["enabled"], "phase": rd["phase"], "message": rd["message"], "scanned": rd["scanned"],
            "total": rd["total"], "signal": sig, "chain": ch, "busy": busy, "now": now, "diag": rd["diag"]}


@app.post("/api/radar/toggle")
async def radar_toggle(request: Request):
    body = await request.json()
    service.radar["enabled"] = bool(body.get("enabled"))
    return {"enabled": service.radar["enabled"]}


@app.get("/api/settings")
async def get_settings():
    return service.settings()


@app.post("/api/settings")
async def set_settings(request: Request):
    body = await request.json()
    try:
        upd = {}
        if "mg_level" in body:
            mg = int(body["mg_level"])
            if mg not in (0, 1, 2, 3):
                raise ValueError
            upd["mg_level"] = mg
        if "stake" in body:
            stake = float(body["stake"])
            if not (0.1 <= stake <= 1000000):
                raise ValueError
            upd["stake"] = stake
        if "sens" in body:
            if body["sens"] not in service.SENS:
                raise ValueError
            upd["sens"] = body["sens"]
        if "delay" in body:
            dl = int(body["delay"])
            if not (0 <= dl <= 60):
                raise ValueError
            upd["delay"] = dl
        if "cats" in body:
            if not isinstance(body["cats"], list):
                raise ValueError
            upd["cats"] = "|".join(str(c) for c in body["cats"])
    except (TypeError, ValueError):
        raise HTTPException(400, "Valeurs invalides")
    for k, val in upd.items():
        store.set_setting(k, val)
    return service.settings()


@app.post("/api/manual")
async def manual(request: Request):
    body = await request.json()
    try:
        return await service.manual(str(body.get("symbol", "")), str(body.get("tf", "")))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(503, str(e) or "Erreur de connexion")


@app.get("/api/chain/{pid}")
async def chain(pid: int):
    rows = store.chain(pid)
    if not rows:
        raise HTTPException(404)
    return {"rows": rows, "busy": pid in service.mg_busy, "now": time.time()}


@app.get("/api/history")
async def history(mode: str = ""):
    return {"items": store.chains(100, mode), "stats": store.stats()}


@app.post("/api/history/clear")
async def history_clear():
    store.clear_history()
    return {"ok": True}


@app.post("/api/override")
async def override(request: Request):
    body = await request.json()
    try:
        rid = int(body.get("id", 0))
    except (TypeError, ValueError):
        raise HTTPException(400, "Valeur invalide")
    res = body.get("result")
    row = store.get(rid)
    if res not in ("WIN", "LOSS", "DRAW") or not row or row["result"] in ("PENDING", "STOP"):
        raise HTTPException(400, "Correction impossible")
    store.override(rid, res)
    return {"ok": True}
