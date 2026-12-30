import asyncio, logging, os, time
from datetime import datetime

from BinaryOptionsToolsV2 import PocketOptionAsync

log = logging.getLogger("dx")

CUR = set("EUR USD GBP JPY AUD CAD CHF NZD TRY RUB CNH SGD HKD MXN ZAR NOK SEK PLN INR BRL AED SAR EGP NGN IDR LBP MAD QAR BHD OMR JOD KES UAH TND DZD YER THB PHP ARS COP CLP VND PKR BDT MYR".split())
CRYPTO = "BTC ETH LTC XRP DOGE SOL ADA BNB DASH DOT MATIC AVAX LINK TRX TON BCH ATOM SHIB PEPE ETC XLM ZEC EOS NEAR UNI APT ARB FIL ALGO POL BITCOIN ETHEREUM".split()
COMMO = "XAU XAG XPT XPD BRENT WTI USCRUDE UKBRENT NATGAS XNG XBR XTI GOLD SILVER COPPER PLATINUM PALLADIUM OIL".split()
INDEX = "SP500 SPX NDX NASDAQ US100 US500 US30 DJI DOW JP225 N225 D30 DE30 DE40 DAX E35 E50 F40 CAC FTSE 100GBP UK100 AUS200 H33 HSI HK50 EU50 STOXX".split()
QUOTE = ("", "USD", "USDT", "EUR", "GBP", "JPY")


def _match(s, lst):
    return any(s == x or (s.startswith(x) and s[len(x):] in QUOTE) for x in lst)


def categorize(sym):
    s = sym.upper().replace("_OTC", "").replace("#", "").replace("-", "").replace("/", "")
    if _match(s, COMMO):
        return "Matières premières"
    if _match(s, CRYPTO):
        return "Crypto"
    if len(s) == 6 and s[:3] in CUR and s[3:] in CUR:
        return "Forex"
    if any(x in s for x in INDEX):
        return "Indices"
    return "Actions & autres"


def pretty(sym):
    s = sym.replace("_otc", "").replace("_OTC", "")
    if len(s) == 6 and s[:3].upper() in CUR and s[3:].upper() in CUR:
        s = s[:3] + "/" + s[3:]
    return s.upper() + " OTC"


def norm(c):
    def g(k):
        try:
            return c[k]
        except Exception:
            return getattr(c, k, None)
    t = g("time")
    if hasattr(t, "timestamp"):
        t = t.timestamp()
    elif isinstance(t, str):
        try:
            t = float(t)
        except ValueError:
            t = datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp()
    t = float(t)
    if t > 1e11:
        t /= 1000
    return {"t": int(t), "o": float(g("open")), "h": float(g("high")), "l": float(g("low")), "c": float(g("close"))}


def norm_list(raw):
    out = {}
    for c in raw or []:
        try:
            n = norm(c)
            out[n["t"]] = n
        except Exception:
            continue
    return [out[k] for k in sorted(out)]


class Broker:
    def __init__(self):
        self.client = None
        self.error = "Connexion en cours…"
        self.ready = False
        self.payouts = {}
        self.names = {}
        self._assets_ts = 0.0

    async def start(self):
        await self._connect()
        asyncio.create_task(self._watchdog())

    async def _connect(self):
        ssid = os.environ.get("POCKET_OPTION_SSID", "").strip()
        if not ssid:
            self.error = "Variable POCKET_OPTION_SSID manquante"
            return
        try:
            if self.client is None:
                self.client = PocketOptionAsync(ssid)
            await self.client.wait_for_assets(timeout=60)
            await self.refresh_assets()
            self.ready = True
            self.error = None
        except Exception as e:
            self.error = f"Connexion impossible : {e}"
            log.warning(self.error)

    async def refresh_assets(self):
        p = await asyncio.wait_for(self.client.payouts(), 30)
        pay = {k: int(v) for k, v in p.items() if k.lower().endswith("_otc")}
        if not pay:
            raise RuntimeError("Aucun marché OTC actif reçu")
        self.payouts = pay
        try:
            for a in await asyncio.wait_for(self.client.active_assets(), 20):
                sym = a.get("symbol") or a.get("asset")
                nm = a.get("name")
                if sym in pay and isinstance(nm, str) and nm.strip():
                    self.names[sym] = nm.strip()
        except Exception:
            pass
        self._assets_ts = time.time()

    async def _watchdog(self):
        while True:
            await asyncio.sleep(10)
            try:
                if not self.ready:
                    await self._connect()
                    continue
                if self.status()["ok"]:
                    if time.time() - self._assets_ts > 600:
                        await self.refresh_assets()
                    continue
                self.error = "Connexion perdue — reconnexion…"
                await asyncio.wait_for(self.client.reconnect(), 30)
                await asyncio.wait_for(self.client.wait_for_assets(timeout=30), 40)
                await self.refresh_assets()
                self.error = None
            except Exception as e:
                self.error = f"Connexion perdue : {e}"

    def status(self):
        c = self.client
        conn = resp = valid = False
        demo = None
        if c is not None:
            try:
                conn = bool(c.is_connected())
                resp = bool(c.is_responsive(90))
                valid = bool(c.is_ssid_valid())
                demo = bool(c.is_demo())
            except Exception:
                pass
        ok = c is not None and self.ready and conn and resp
        return {"ok": ok, "connected": conn, "responsive": resp, "ssid_valid": valid, "demo": demo,
                "message": None if ok else (self.error or "Connexion perdue"), "markets": len(self.payouts)}

    def markets(self):
        out = {}
        for s, p in sorted(self.payouts.items()):
            out.setdefault(categorize(s), []).append({"symbol": s, "name": pretty(s), "payout": p})
        return out

    def label(self, sym):
        return pretty(sym)

    async def candles(self, sym, tf, count):
        raw = await asyncio.wait_for(self.client.candles(sym, tf, count=count), 25)
        return norm_list(raw)

    async def candles_many(self, syms, tf, count):
        raw = await asyncio.wait_for(self.client.candles_many(syms, tf, count=count), 30)
        return {s: norm_list(v) for s, v in raw.items()}

    async def partial(self, sym, start):
        secs = int(time.time() - start) + 3
        ticks = await asyncio.wait_for(self.client.ticks(sym, secs), 15)
        pts = []
        for ts, p in ticks:
            ts = float(ts)
            if ts > 1e11:
                ts /= 1000
            if ts >= start:
                pts.append((ts, float(p)))
        if len(pts) < 3:
            return None
        pts.sort()
        pr = [p for _, p in pts]
        return {"t": int(start), "o": pr[0], "h": max(pr), "l": min(pr), "c": pr[-1]}


broker = Broker()


async def ticks_raw(sym, secs):
    raw = await asyncio.wait_for(broker.client.ticks(sym, secs), 15)
    out = []
    for ts, p in raw:
        ts = float(ts)
        if ts > 1e11:
            ts /= 1000
        out.append((ts, float(p)))
    out.sort()
    return out
