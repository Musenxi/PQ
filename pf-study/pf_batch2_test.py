#!/usr/bin/env python3
"""PF batch 2 (lizi 2026-12-13: 其他呢回测一下). Remaining untested ideas,
in-sample full recorded sample, clean conventions ($5 VWAP, mirage >=0.10,
fees deducted, official settlement):
 F ETH leader offsets T+60/120/150/180 (dist filter 2.1bps scaled)
 G BTC open-snipe T+5/10/15/20 leader, |dist|>=5/10
 H prev-window momentum / reversal, buy at T+60 cap 0.85
 I spot velocity: dist widened >=$20 over T+30..T+60, buy leader T+60
 J pre-open next window: buy 5m-trend side at ~T-30, cap 0.60
"""
import json, bisect, gzip, glob, math
from collections import defaultdict

BTC_OFF = (5, 10, 15, 20, 30, 60)
ETH_OFF = (60, 120, 150, 180)
FILES = sorted(glob.glob("/home/hatch/workspace/pf-recorder/data/pfbook-*.jsonl*"))
spots_b, spots_e, official, snap, pre = [], [], {}, {}, {}
windows_b, windows_e = set(), set()
last_t = 0.0
for p in FILES:
    op = gzip.open if p.endswith(".gz") else open
    with op(p, "rt") as f:
        for l in f:
            if '"type":"spot"' in l or '"type": "spot"' in l:
                r = json.loads(l)
                t = float(r["_recv"]); last_t = max(last_t, t)
                (spots_e if r.get("sym") == "ETHUSDT" else spots_b).append(
                    (t, float(r["p"])))
            elif "updown-5m-" in l:
                r = json.loads(l)
                slug = r.get("slug") or ""
                is_b = slug.startswith("btc-updown-5m-")
                is_e = slug.startswith("eth-updown-5m-")
                if not (is_b or is_e):
                    continue
                try:
                    w = int(slug.rsplit("-", 1)[1])
                except ValueError:
                    continue
                if r.get("type") == "book":
                    (windows_b if is_b else windows_e).add(slug)
                    recv = float(r["_recv"])
                    for off in (BTC_OFF if is_b else ETH_OFF):
                        if recv >= w + off:
                            key = (slug, off); prev = snap.get(key)
                            if prev is None or recv < prev[0]:
                                snap[key] = (recv, r.get("asks"), r.get("bids"))
                    if is_b and w - 60 <= recv <= w - 5:
                        prev = pre.get(slug)
                        if prev is None or abs(recv - (w - 30)) < abs(prev[0] - (w - 30)):
                            pre[slug] = (recv, r.get("asks"), r.get("bids"))
                elif r.get("type") == "cat":
                    try:
                        vd = (r.get("markets") or [{}])[0].get("variantData") or {}
                    except Exception:
                        vd = {}
                    s0, s1 = vd.get("startPrice"), vd.get("endPrice")
                    prev = official.get(slug, (None, None))
                    official[slug] = (s0 if s0 is not None else prev[0],
                                      s1 if s1 is not None else prev[1])

def mk(spots):
    spots.sort()
    st = [s[0] for s in spots]; sp = [s[1] for s in spots]
    def f(t):
        i = bisect.bisect_right(st, t) - 1
        return sp[i] if i >= 0 else None
    return f
spot_b, spot_e = mk(spots_b), mk(spots_e)
def fee(p): return 0.02 * min(p, 1 - p)
def buy_vwap(ladder, usd=5.0):
    spent = shares = 0.0
    for p, sz in ladder or []:
        if p is None or sz is None or p <= 0: continue
        take = min(usd - spent, p * sz)
        if take <= 0: break
        shares += take / p; spent += take
        if spent >= usd - 1e-9: return spent / shares
    return None

stats = defaultdict(lambda: [0, 0, 0.0, 0.0])
def add(key, up, win_up, win_pay, avg):
    shares = 5.0 / (avg + fee(avg))
    pnl = shares * (win_pay if up else 1.0 - win_pay) - 5.0
    s = stats[key]; s[0] += 1; s[1] += 1 if up == win_up else 0
    s[2] += avg; s[3] += pnl

def settle(slug, w, spotf):
    off_s, off_e = official.get(slug, (None, None))
    strike = off_s if off_s is not None else spotf(w + 2)
    if strike is None: return None
    if off_s is not None and off_e is not None:
        return strike, off_e > off_s, (1.0 if off_e > off_s else
                                      0.0 if off_e < off_s else 0.5)
    final = spotf(w + 300)
    if final is None: return None
    return strike, final > strike, (1.0 if final > strike else 0.0)

# F: ETH offsets
n_e = 0
for slug in windows_e:
    w = int(slug.rsplit("-", 1)[1])
    if w + 300 > last_t - 5: continue
    s = settle(slug, w, spot_e)
    if not s: continue
    n_e += 1
    strike, win_up, win_pay = s
    for off in ETH_OFF:
        c = snap.get((slug, off))
        if not c: continue
        recv, asks, bids = c
        now_px = spot_e(recv)
        if now_px is None: continue
        dist = now_px - strike
        if abs(dist) / strike < 0.00021: continue
        up = dist > 0
        lad = asks if up else [[1-p, sz] for p, sz in (bids or [])]
        avg = buy_vwap(lad)
        if avg is None or not (0.10 <= avg <= 0.85): continue
        add(f"F ETH T+{off}", up, win_up, win_pay, avg)

# BTC families G/H/I/J
prev_win = {}
n_b = 0
for slug in sorted(windows_b, key=lambda s: int(s.rsplit("-", 1)[1])):
    w = int(slug.rsplit("-", 1)[1])
    if w + 300 > last_t - 5: continue
    s = settle(slug, w, spot_b)
    if not s: continue
    n_b += 1
    strike, win_up, win_pay = s
    prev_win[w] = win_up
    # G open-snipe
    for off in (5, 10, 15, 20):
        c = snap.get((slug, off))
        if not c: continue
        recv, asks, bids = c
        now_px = spot_b(recv)
        if now_px is None: continue
        dist = now_px - strike
        for lim in (5, 10):
            if abs(dist) < lim: continue
            up = dist > 0
            lad = asks if up else [[1-p, sz] for p, sz in (bids or [])]
            avg = buy_vwap(lad)
            if avg is None or not (0.10 <= avg <= 0.85): continue
            add(f"G snipe T+{off} |d|>={lim}", up, win_up, win_pay, avg)
    # H prev-window
    c = snap.get((slug, 60))
    if c and (w - 300) in prev_win:
        recv, asks, bids = c
        for name, up in (("momentum", prev_win[w - 300]),
                         ("reversal", not prev_win[w - 300])):
            lad = asks if up else [[1-p, sz] for p, sz in (bids or [])]
            avg = buy_vwap(lad)
            if avg is None or not (0.10 <= avg <= 0.85): continue
            add(f"H prev-{name}", up, win_up, win_pay, avg)
    # I velocity
    c30, c60 = snap.get((slug, 30)), snap.get((slug, 60))
    if c30 and c60:
        p30, p60 = spot_b(c30[0]), spot_b(c60[0])
        if p30 is not None and p60 is not None:
            d30, d60 = p30 - strike, p60 - strike
            if abs(d60) >= 10 and (d60 - d30) * (1 if d60 > 0 else -1) >= 20:
                up = d60 > 0
                lad = c60[1] if up else [[1-p, sz] for p, sz in (c60[2] or [])]
                avg = buy_vwap(lad)
                if avg is not None and 0.10 <= avg <= 0.85:
                    add("I velocity>=20", up, win_up, win_pay, avg)
    # J pre-open trend side
    c = pre.get(slug)
    if c:
        recv, asks, bids = c
        p_now, p_5m = spot_b(recv), spot_b(recv - 300)
        if p_now is not None and p_5m is not None and p_now != p_5m:
            up = p_now > p_5m
            lad = asks if up else [[1-p, sz] for p, sz in (bids or [])]
            avg = buy_vwap(lad)
            if avg is not None and 0.10 <= avg <= 0.60:
                add("J pre-open trend cap0.60", up, win_up, win_pay, avg)

print(f"completed windows: BTC {n_b}, ETH {n_e}")
print(f"{'config':<28} {'n':>5} {'win%':>6} {'avgPx':>7} {'win-ask':>8} {'z':>6} {'PnL':>9}")
for key in sorted(stats):
    n, wins, px, pnl = stats[key]
    if n == 0: continue
    wr, av = wins / n, px / n; wa = wr - av
    se = math.sqrt(wr * (1 - wr) / n)
    print(f"{key:<28} {n:>5} {wr:>6.3f} {av:>7.4f} {wa:>+8.4f} {wa/se:>+6.2f} {pnl:>+9.2f}")
print("DONE")
