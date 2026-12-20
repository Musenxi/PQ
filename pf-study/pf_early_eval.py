#!/usr/bin/env python3
"""Frozen PF forward read (E1/E4 early momentum + R2 tail rule) on PF's OWN book.

Reads all ~/workspace/pf-recorder/data/pfbook-*.jsonl(.gz), Binance spot rows
as Chainlink proxy for strike (spot at w+2) and final (spot at w+298).
E1: T+60, |dist|>=10, leading side, $5-VWAP<=0.85.
E4: T+120, same. R2: T-30, lagging side, dist<25, $5-VWAP<=0.15.
PF taker fee 2%*min(p,1-p); $5 stake. Prints JSON to stdout.
"""
import json, bisect, gzip, glob, collections

rows = []
for p in sorted(glob.glob("/home/hatch/workspace/pf-recorder/data/pfbook-*.jsonl*")):
    op = gzip.open if p.endswith(".gz") else open
    with op(p, "rt") as f:
        rows += [json.loads(l) for l in f]
spots = sorted((float(r["_recv"]), float(r["p"])) for r in rows if r["type"] == "spot")
st = [s[0] for s in spots]

def spot_at(t):
    i = bisect.bisect_left(st, t)
    c = [spots[j] for j in (i - 1, i) if 0 <= j < len(spots)]
    return min(c, key=lambda s: abs(s[0] - t))[1] if c else None

books = collections.defaultdict(list)
for r in rows:
    if r["type"] == "book":
        books[r["slug"]].append(r)

def vwap(ladder, usd=5.0):
    spent = shares = 0.0
    for p, sz in ladder:
        if p is None or sz is None or p <= 0:
            continue
        take = min(usd - spent, p * sz)
        if take <= 0:
            break
        shares += take / p; spent += take
        if spent >= usd - 1e-9:
            return spent / shares
    return None

def fee(p):
    return 0.02 * min(p, 1 - p)

now = spots[-1][0] if spots else 0
out = {"completed_windows": 0, "rules": {}}
res = {
    "E1": {"n": 0, "wins": 0, "pnl": 0.0, "px": 0.0},
    "E4": {"n": 0, "wins": 0, "pnl": 0.0, "px": 0.0},
    "R2": {"n": 0, "wins": 0, "pnl": 0.0, "px": 0.0},
}
for slug, bs in books.items():
    w = int(slug.rsplit("-", 1)[1]); end = w + 300
    if end > now - 5:
        continue
    out["completed_windows"] += 1
    strike, final = spot_at(w + 2), spot_at(end - 2)
    if strike is None or final is None:
        continue
    win_up = final > strike
    for name, off, lead, dmax, cap in (
        ("E1", 60, True, 10, 0.85),
        ("E4", 120, True, 10, 0.85),
    ):
        snap = min(bs, key=lambda r: abs(float(r["_recv"]) - (w + off)))
        if abs(float(snap["_recv"]) - (w + off)) > 12:
            continue
        sd = spot_at(w + off)
        if sd is None:
            continue
        dist = sd - strike
        if abs(dist) < dmax:
            continue
        side_up = dist > 0
        ladder = snap["asks"] if side_up else [[1 - p, sz] for p, sz in snap["bids"]]
        avg = vwap(ladder)
        if avg is None or avg > cap:
            continue
        shares = 5.0 / (avg + fee(avg))
        won = side_up == win_up
        r = res[name]
        r["n"] += 1; r["wins"] += won
        r["pnl"] += (shares - 5.0) if won else -5.0
        r["px"] += avg
    # R2: lagging side at T-30
    snap = min(bs, key=lambda r: abs(float(r["_recv"]) - (end - 30)))
    if abs(float(snap["_recv"]) - (end - 30)) > 12:
        continue
    s30 = spot_at(end - 30)
    if s30 is None:
        continue
    dist = s30 - strike
    if abs(dist) >= 25:
        continue
    lag_up = dist < 0
    ladder = snap["asks"] if lag_up else [[1 - p, sz] for p, sz in snap["bids"]]
    avg = vwap(ladder)
    if avg is None or avg > 0.15:
        continue
    shares = 5.0 / (avg + fee(avg))
    won = lag_up == win_up
    r = res["R2"]
    r["n"] += 1; r["wins"] += won
    r["pnl"] += (shares - 5.0) if won else -5.0
    r["px"] += avg

for name, r in res.items():
    out["rules"][name] = {
        "n": r["n"],
        "win_rate": (r["wins"] / r["n"]) if r["n"] else None,
        "avg_vwap": (r["px"] / r["n"]) if r["n"] else None,
        "win_minus_ask": ((r["wins"] / r["n"]) - (r["px"] / r["n"])) if r["n"] else None,
        "pnl": r["pnl"],
        "per_trade": (r["pnl"] / r["n"]) if r["n"] else None,
    }
print(json.dumps(out, indent=1))
