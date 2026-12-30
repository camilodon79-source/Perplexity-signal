from statistics import mean, pstdev


def ema(v, n):
    k = 2 / (n + 1)
    e = v[0]
    out = [e]
    for x in v[1:]:
        e = x * k + e * (1 - k)
        out.append(e)
    return out


def rsi(c, n=14):
    if len(c) < n + 1:
        return None
    g = l = 0.0
    for i in range(1, n + 1):
        d = c[i] - c[i - 1]
        g += max(d, 0)
        l += max(-d, 0)
    g /= n
    l /= n
    for i in range(n + 1, len(c)):
        d = c[i] - c[i - 1]
        g = (g * (n - 1) + max(d, 0)) / n
        l = (l * (n - 1) + max(-d, 0)) / n
    if l == 0:
        return 100.0 if g > 0 else 50.0
    return 100 - 100 / (1 + g / l)


def atr(cs, n=14):
    trs = []
    for i in range(1, len(cs)):
        p = cs[i - 1]["c"]
        trs.append(max(cs[i]["h"] - cs[i]["l"], abs(cs[i]["h"] - p), abs(cs[i]["l"] - p)))
    t = trs[-n:]
    return mean(t) if t else 0.0


def analyze(cs):
    # cs: bougies reelles, de la plus ancienne a la plus recente (la derniere peut etre partielle)
    if len(cs) < 40:
        return None
    o = [x["o"] for x in cs]
    h = [x["h"] for x in cs]
    l = [x["l"] for x in cs]
    c = [x["c"] for x in cs]
    price = c[-1]
    a = atr(cs)
    if a <= 0 or price <= 0 or a / price < 1e-7:
        return {"direction": None, "reliability": 0, "reasons": ["Marche plat"], "buy": 0, "sell": 0}
    last = cs[-1]
    rng = last["h"] - last["l"]
    if rng > 3.5 * a:
        return {"direction": None, "reliability": 0, "reasons": ["Mouvement trop brutal"], "buy": 0, "sell": 0}

    e5, e13, e34 = ema(c, 5), ema(c, 13), ema(c, 34)
    trend = (e5[-1] - e34[-1]) / a
    w = c[-20:]
    sma, sd = mean(w), pstdev(w)
    up, lo = sma + 2 * sd, sma - 2 * sd
    pb = (price - lo) / (up - lo) if up > lo else 0.5
    r14, r7 = rsi(c, 14), rsi(c, 7)
    m = [x - y for x, y in zip(ema(c, 12), ema(c, 26))]
    sg = ema(m, 9)
    hist, hist_p = m[-1] - sg[-1], m[-2] - sg[-2]

    body = abs(last["c"] - last["o"])
    lw = min(last["o"], last["c"]) - last["l"]
    uw = last["h"] - max(last["o"], last["c"])
    prev = cs[-2]
    bull_eng = prev["c"] < prev["o"] and last["c"] > last["o"] and last["o"] <= prev["c"] and last["c"] >= prev["o"]
    bear_eng = prev["c"] > prev["o"] and last["c"] < last["o"] and last["o"] >= prev["c"] and last["c"] <= prev["o"]
    dn = up_s = 0
    for i in range(len(c) - 1, 0, -1):
        if c[i] < c[i - 1] and up_s == 0:
            dn += 1
        elif c[i] > c[i - 1] and dn == 0:
            up_s += 1
        else:
            break

    b = s = 0
    rb, rs = [], []

    def add_b(p, t):
        nonlocal b
        b += p
        rb.append(t)

    def add_s(p, t):
        nonlocal s
        s += p
        rs.append(t)

    if pb <= 0.05:
        add_b(22, "Prix sous la bande de Bollinger basse")
    elif pb <= 0.15:
        add_b(10, "Prix proche de la bande basse")
    if pb >= 0.95:
        add_s(22, "Prix au-dessus de la bande de Bollinger haute")
    elif pb >= 0.85:
        add_s(10, "Prix proche de la bande haute")
    if r7 is not None and r14 is not None:
        if r7 < 20:
            add_b(18, "RSI(7) en survente extreme")
        elif r14 < 32:
            add_b(10, "RSI(14) en survente")
        if r7 > 80:
            add_s(18, "RSI(7) en surachat extreme")
        elif r14 > 68:
            add_s(10, "RSI(14) en surachat")
    if rng > 0 and pb < 0.35 and lw >= 0.5 * rng:
        add_b(14, "Rejet haussier (longue meche basse)")
    if rng > 0 and pb > 0.65 and uw >= 0.5 * rng:
        add_s(14, "Rejet baissier (longue meche haute)")
    if bull_eng and pb < 0.5:
        add_b(10, "Englobante haussiere")
    if bear_eng and pb > 0.5:
        add_s(10, "Englobante baissiere")
    if dn >= 4:
        add_b(8, f"{dn} bougies baissieres d'affilee (epuisement)")
    if up_s >= 4:
        add_s(8, f"{up_s} bougies haussieres d'affilee (epuisement)")

    if r14 is not None:
        near = abs(price - e13[-1]) <= 0.5 * a
        if e5[-1] > e13[-1] > e34[-1] and trend > 0.8 and near and 40 <= r14 <= 62:
            add_b(20, "Reprise de tendance haussiere apres repli")
        if e5[-1] < e13[-1] < e34[-1] and trend < -0.8 and near and 38 <= r14 <= 60:
            add_s(20, "Reprise de tendance baissiere apres rebond")
    if trend > 1.5 and s:
        s = max(0, s - 15)
    if trend < -1.5 and b:
        b = max(0, b - 15)
    if hist > hist_p and hist < 0:
        add_b(8, "MACD : momentum baissier qui s'essouffle")
    if hist < hist_p and hist > 0:
        add_s(8, "MACD : momentum haussier qui s'essouffle")

    if b > s:
        d, edge, reasons = "BUY", b - s, rb
    elif s > b:
        d, edge, reasons = "SELL", s - b, rs
    else:
        d, edge, reasons = None, 0, []
    if d is None or len(reasons) < 2 or max(b, s) < 32:
        return {"direction": None, "reliability": int(min(60, 40 + edge * 0.4)), "reasons": ["Pas de confluence suffisante"], "buy": b, "sell": s}
    rel = int(min(92, 52 + edge * 0.5))
    return {"direction": d, "reliability": rel, "reasons": reasons, "buy": b, "sell": s}


def stress(cs, direction, steps, thr=65):
    # Scenario de test (pas une donnee de marche) : si la bougie va contre le signal de 0.8 ATR,
    # l'analyse confirme-t-elle encore le meme sens ? Renvoie une liste de booleens, un par niveau MG.
    cur = list(cs)
    a = atr(cs)
    out = []
    for _ in range(steps):
        last = cur[-1]
        o = last["c"]
        c = o + (-0.8 * a if direction == "BUY" else 0.8 * a)
        cur.append({"t": last["t"] + 1, "o": o, "h": max(o, c) + 0.1 * a, "l": min(o, c) - 0.1 * a, "c": c})
        r = analyze(cur)
        out.append(bool(r and r["direction"] == direction and r["reliability"] >= thr))
    return out
