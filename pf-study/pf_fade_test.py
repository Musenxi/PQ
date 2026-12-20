#!/usr/bin/env python3
"""PF BTC 5m: big-move delayed fade test (lizi's idea, 2026-12-13).

Rule grid (in-sample, full recorded sample, clean conventions):
- trigger at T+60: |spot - strike| >= D, D in {50, 75, 100}
- entry at T+E, E in {150, 180, 210, 240}: buy the side OPPOSITE the
  trigger move (fade), $5 VWAP, cap in {0.35, 0.50}, mirage filter >= 0.10
- fees deducted, official endPrice settlement, hold to end
Streaming: per window keep first snapshot >= each offset of interest.
"""
import json, bisect, gzip, glob, math
from collections import defaultdict

TRIG_T = 60
ENTRIES = (150, 180, 210, 240)
DS = (50, 75, 100)
CAPS = (0.35, 0.50)
OFFSETS = (TRIG_T,) + ENTRIES

FILES = sorted(glob.glob("/home/hatch/workspace/pf-recorder/data/pfbook-*.jsonl*"))
spots = []
official = {}
windows = set()
snap = {}  # (slug, offset) -> (recv, asks, bids)
last_spot_t = 0.0
for p in FILES:
    op = gzip.open if p.endswith(".gz") else open
    with op(p, "rt") as f:
        for l in f:
            if '"type":"spot"' in l or '"type": "spot"' in l:
                r = json.loads(l)
                if r.get("sym") != "ETHUSDT":
                    t = float(r["_recv"])
                    last_spot_t = max(last_spot_t, t)
                    spots.append((t, float(r["p"])))
            elif "btc-updown-5m-" in l:
                r = json.loads(l)
                slug = r.get("slug") or ""
                if not slug.startswith("btc-updown-5m-"):
                    continue
                try:
                    w = int(slug.rsplit("-", 1)[1])
                except ValueError:
                    continue
                if r.get("type") == "book":
                    windows.add(slug)
                    recv = float(r["_recv"])
                    for off in OFFSETS:
                        if recv >= w + off:
                            key = (slug, off)
                            prev = snap.get(key)
                            if prev is None or recv < prev[0]:
                                snap[key] = (recv, r.get("asks"), r.get("bids"))
                elif r.get("type") == "cat":
                    try:
                        vd = (r.get("markets") or [{}])[0].get("variantData") or {}
                    except Exception:
                        vd = {}
                    s0, s1 = vd.get("startPrice"), vd.get("endPrice")
                    prev = official.get(slug, (None, None))
                    official[slug] = (s0 if s0 is not None else prev[0],
                                      s1 if s1 is not None else prev[1])

spots.sort()
st = [s[0] for s in spots]
sp = [s[1] for s in spots]

def spot_le(t):
    i = bisect.bisect_right(st, t) - 1
    return sp[i] if i >= 0 else None

def fee(p):
    return 0.02 * min(p, 1 - p)

def buy_vwap(ladder, usd):
    spent = shares = 0.0
    for p, sz in ladder or []:
        if p is None or sz is None or p <= 0:
            continue
        take = min(usd - spent, p * sz)
        if take <= 0:
            break
        shares += take / p
        spent += take
        if spent >= usd - 1e-9:
            return spent / shares
    return None

now = last_spot_t
stats = defaultdict(lambda: [0, 0, 0.0, 0.0])  # (D,E,cap) -> n, wins, px, pnl
n_windows = 0

for slug in windows:
    w = int(slug.rsplit("-", 1)[1])
    end = w + 300
    if end > now - 5:
        continue
    n_windows += 1
    off_s, off_e = official.get(slug, (None, None))
    strike = off_s if off_s is not None else spot_le(w + 2)
    if strike is None:
        continue
    if off_s is not None and off_e is not None:
        win_pay = 1.0 if off_e > off_s else (0.0 if off_e < off_s else 0.5)
        win_up = off_e > off_s
    else:
        final = spot_le(end)
        if final is None:
            continue
        win_up = final > strike
        win_pay = 1.0 if win_up else 0.0
    trig = snap.get((slug, TRIG_T))
    if trig is None:
        continue
    spot_trig = spot_le(trig[0])
    if spot_trig is None:
        continue
    dist = spot_trig - strike
    fade_up = dist < 0  # buy Up if the big move was down, and vice versa
    for D in DS:
        if abs(dist) < D:
            continue
        for E in ENTRIES:
            c = snap.get((slug, E))
            if c is None:
                continue
            _, asks, bids = c
            ladder = asks if fade_up else [[1 - p, sz] for p, sz in (bids or [])]
            avg = buy_vwap(ladder, 5.0)
            if avg is None or avg < 0.10:
                continue
            for cap in CAPS:
                if avg > cap:
                    continue
                shares = 5.0 / (avg + fee(avg))
                pnl = shares * (win_pay if fade_up else 1.0 - win_pay) - 5.0
                s = stats[(D, E, cap)]
                s[0] += 1
                s[1] += 1 if (fade_up == win_up) else 0
                s[2] += avg
                s[3] += pnl

print(f"completed BTC windows with books: {n_windows}")
print(f"{'D>=':>5} {'entry':>6} {'cap':>5} {'n':>5} {'win%':>6} {'avgPx':>7} "
      f"{'win-ask':>8} {'z':>6} {'PnL':>9} {'PnL/tr':>8}")
for D in DS:
    for E in ENTRIES:
        for cap in CAPS:
            n, wins, px, pnl = stats[(D, E, cap)]
            if n == 0:
                print(f"{D:>5} T+{E:<4} {cap:>5} {0:>5}  -")
                continue
            wr, av = wins / n, px / n
            wa = wr - av
            se = math.sqrt(wr * (1 - wr) / n)
            print(f"{D:>5} T+{E:<4} {cap:>5} {n:>5} {wr:>6.3f} {av:>7.4f} "
                  f"{wa:>+8.4f} {wa/se:>+6.2f} {pnl:>+9.2f} {pnl/n:>+8.3f}")
print("DONE")
