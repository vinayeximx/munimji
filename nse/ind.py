"""Indicators and statistics. Lists in, lists out (None until there is enough data)."""

import math


def sma(xs, n):
    out, s = [None] * len(xs), 0.0
    for i, x in enumerate(xs):
        s += x
        if i >= n:
            s -= xs[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def ema(xs, n):
    """EMA seeded with the SMA of the first n values (the usual charting convention)."""
    out = [None] * len(xs)
    if len(xs) < n:
        return out
    k = 2.0 / (n + 1)
    e = sum(xs[:n]) / n
    out[n - 1] = e
    for i in range(n, len(xs)):
        e = xs[i] * k + e * (1 - k)
        out[i] = e
    return out


def rsi(closes, n=14):
    """Wilder's RSI."""
    out = [None] * len(closes)
    if len(closes) <= n:
        return out
    gains = losses = 0.0
    for i in range(1, n + 1):
        d = closes[i] - closes[i - 1]
        gains += max(d, 0)
        losses += max(-d, 0)
    ag, al = gains / n, losses / n
    out[n] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (n - 1) + max(d, 0)) / n
        al = (al * (n - 1) + max(-d, 0)) / n
        out[i] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def true_ranges(bars):
    out = []
    for i, b in enumerate(bars):
        if i == 0:
            out.append(b.h - b.l)
        else:
            pc = bars[i - 1].c
            out.append(max(b.h - b.l, abs(b.h - pc), abs(b.l - pc)))
    return out


def atr(bars, n=14):
    """Wilder's ATR."""
    tr = true_ranges(bars)
    out = [None] * len(bars)
    if len(bars) < n:
        return out
    a = sum(tr[:n]) / n
    out[n - 1] = a
    for i in range(n, len(bars)):
        a = (a * (n - 1) + tr[i]) / n
        out[i] = a
    return out


def macd(closes, fast=12, slow=26, sig=9):
    ef, es = ema(closes, fast), ema(closes, slow)
    line = [None if (a is None or b is None) else a - b for a, b in zip(ef, es)]
    start = next((i for i, v in enumerate(line) if v is not None), None)
    signal = [None] * len(closes)
    if start is not None:
        s = ema(line[start:], sig)
        signal[start:] = s
    hist = [None if (a is None or b is None) else a - b for a, b in zip(line, signal)]
    return line, signal, hist


def adx(bars, n=14):
    """Wilder's ADX. Above ~25 = trending, below ~20 = range-bound."""
    out = [None] * len(bars)
    if len(bars) < 2 * n + 1:
        return out
    pdm, ndm, tr = [0.0], [0.0], [0.0]
    for i in range(1, len(bars)):
        up = bars[i].h - bars[i - 1].h
        dn = bars[i - 1].l - bars[i].l
        pdm.append(up if up > dn and up > 0 else 0.0)
        ndm.append(dn if dn > up and dn > 0 else 0.0)
        pc = bars[i - 1].c
        tr.append(max(bars[i].h - bars[i].l, abs(bars[i].h - pc), abs(bars[i].l - pc)))
    atr_s, p_s, n_s = sum(tr[1:n + 1]), sum(pdm[1:n + 1]), sum(ndm[1:n + 1])
    dxs = []
    for i in range(n + 1, len(bars) + 1):
        if i > n + 1:
            atr_s = atr_s - atr_s / n + tr[i - 1]
            p_s = p_s - p_s / n + pdm[i - 1]
            n_s = n_s - n_s / n + ndm[i - 1]
        pdi = 100 * p_s / atr_s if atr_s else 0
        ndi = 100 * n_s / atr_s if atr_s else 0
        dx = 100 * abs(pdi - ndi) / (pdi + ndi) if (pdi + ndi) else 0
        dxs.append((i - 1, dx))
    if len(dxs) < n:
        return out
    a = sum(d for _, d in dxs[:n]) / n
    out[dxs[n - 1][0]] = a
    for idx, dx in dxs[n:]:
        a = (a * (n - 1) + dx) / n
        out[idx] = a
    return out


def vwap(bars):
    """Session VWAP per bar (typical price x volume). Bars with zero volume
    (Yahoo's 09:15 NSE bar) carry the previous value, or the typical price."""
    out, pv, vv = [], 0.0, 0.0
    for b in bars:
        tp = (b.h + b.l + b.c) / 3
        pv += tp * b.v
        vv += b.v
        out.append(pv / vv if vv else tp)
    return out


def bollinger(closes, n=20, k=2.0):
    mid = sma(closes, n)
    up, lo = [None] * len(closes), [None] * len(closes)
    for i in range(n - 1, len(closes)):
        w = closes[i - n + 1:i + 1]
        m = mid[i]
        sd = math.sqrt(sum((x - m) ** 2 for x in w) / n)
        up[i], lo[i] = m + k * sd, m - k * sd
    return mid, up, lo


def pivots(h, l, c):
    """Classic floor pivots from the previous session."""
    p = (h + l + c) / 3
    return {"P": p, "R1": 2 * p - l, "S1": 2 * p - h, "R2": p + (h - l), "S2": p - (h - l),
            "R3": h + 2 * (p - l), "S3": l - 2 * (h - p)}


def swing_levels(bars, left=3, right=3, tol_pct=1.0, top=4):
    """Support / resistance from swing highs and lows, clustered within tol_pct.
    Returns [(level, touches)] strongest first."""
    pts = []
    for i in range(left, len(bars) - right):
        w = bars[i - left:i + right + 1]
        if bars[i].h == max(b.h for b in w):
            pts.append(bars[i].h)
        if bars[i].l == min(b.l for b in w):
            pts.append(bars[i].l)
    pts.sort()
    clusters = []
    for p in pts:
        if clusters and abs(p - clusters[-1][-1]) / clusters[-1][-1] * 100 <= tol_pct:
            clusters[-1].append(p)
        else:
            clusters.append([p])
    lv = [(sum(c) / len(c), len(c)) for c in clusters]
    lv.sort(key=lambda x: -x[1])
    return lv[:top * 3]


# ---------------------------------------------------------------- statistics

def wilson(k, n, z=1.96):
    """95% Wilson interval for a proportion k/n, as (low, high) fractions."""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def percentile(xs, q):
    if not xs:
        return None
    s = sorted(xs)
    k = (len(s) - 1) * q / 100.0
    f, c = math.floor(k), math.ceil(k)
    if f == c:
        return s[int(k)]
    return s[f] + (s[c] - s[f]) * (k - f)


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def last(xs):
    for v in reversed(xs):
        if v is not None:
            return v
    return None
