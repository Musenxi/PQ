#!/usr/bin/env python3
"""PF recorder status snapshot: basis curve @T-30, frozen R2, E1/E4 early-momentum.

Reads ~/workspace/pf-recorder/data/pfbook-*.jsonl[.gz]. Strike = official
Chainlink startPrice when the (patched) cat row has it, else Binance proxy
(spot at w+2). Settlement = Binance spot at w+298 vs strike.
"""
import json, bisect, gzip, glob, collections, os

DATA = "/home/hatch/workspace/pf-recorder/data"

rows = []
for fn in sorted(glob.glob(DATA + "/pfbook-*.jsonl*")):
    op = gzip.open if fn.endswith(".gz") else open
    with op(fn, "rt") as f:
        rows += [json.loads(l) for l in f]

spots = sorted((float(r["_recv"]), float(r["p"])) for r in rows if r["type"] == "spot")
st = [s[0] for s in spots]

def spot_at(t):
    i = bisect.bisect_left(st, t)
    c = [spots[j] for j in (i - 1, i) if 0 <= j < len(spots)]
    return min(c, key=lambda s: abs(s[0] - t))[1] if c else None

def strike_of(slug):
    return strikes.get(slug)

strikes, strike_src = {}, {}
for r in rows:
    if r["type"] == "cat":
        m = r["markets"][0]
        vd = m.get("variantData") or r.get("variantData") or {}
        if vd.get("startPrice"):
            strikes[m.get("categorySlug")] = vd["startPrice"]
            strike_src[m.get("categorySlug")] = "official"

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

now = spots[-1][0]
basis = {}
r2 = {"n": 0, "wins": 0, "pnl": 0.0}
early = {"E1": {"n": 0, "wins": 0, "pnl": 0.0, "px": 0.0},
         "E4": {"n": 0, "wins": 0, "pnl": 0.0, "px": 0.0}}
n_win = 0
for slug, bs in books.items():
    w = int(slug.rsplit("-", 1)[1]); end = w + 300
    if end > now - 5:
        continue
    strike = strike_of(slug)
    src = strike_src.get(slug)
    if strike is None:
        strike = spot_at(w + 2)
        src = "proxy"
    final = spot_at(end - 2)
    if strike is None or final is None:
        continue
    n_win += 1
    win_up = final > strike
    # --- basis curve @T-30, lagging side
    snap30 = min(bs, key=lambda r: abs(float(r["_recv"]) - (end - 30)))
    if abs(float(snap30["_recv"]) - (end - 30)) <= 12:
        s30 = spot_at(end - 30)
        if s30 is not None:
            dist = s30 - strike
            lag_up = dist < 0
            ladder = snap30["asks"] if lag_up else [[1 - p, sz] for p, sz in snap30["bids"]]
            px = vwap(ladder)
            if px is not None:
                b = sum(1 for e in (10, 25, 50, 100) if abs(dist) >= e)
                s = basis.setdefault(b, [0, 0, 0.0])
                s[0] += 1; s[1] += (win_up if lag_up else not win_up); s[2] += px
                if abs(dist) < 25 and px <= 0.15:
                    shares = 5.0 / (px + fee(px))
                    won = win_up if lag_up else not win_up
                    r2["n"] += 1; r2["wins"] += won
                    r2["pnl"] += (shares - 5.0) if won else -5.0
    # --- early momentum E1 (T+60) / E4 (T+120), leading side
    for off, name in ((60, "E1"), (120, "E4")):
        snap = min(bs, key=lambda r: abs(float(r["_recv"]) - (w + off)))
        if abs(float(snap["_recv"]) - (w + off)) > 12:
            continue
        sd = spot_at(w + off)
        if sd is None:
            continue
        dist = sd - strike
        if abs(dist) < 10:
            continue
        side_up = dist > 0
        ladder = snap["asks"] if side_up else [[1 - p, sz] for p, sz in snap["bids"]]
        avg = vwap(ladder)
        if avg is None or avg > 0.85:
            continue
        shares = 5.0 / (avg + fee(avg))
        won = side_up == win_up
        e = early[name]
        e["n"] += 1; e["wins"] += won; e["pnl"] += (shares - 5.0) if won else -5.0; e["px"] += avg

print(f"windows settled: {n_win} (official strikes: {len(strike_src)})")
print("--- PF basis curve @T-30 (lagging side, $5 VWAP)")
for b, (n, wn, pxs) in sorted(basis.items()):
    lab = ["$0-10", "$10-25", "$25-50", "$50-100", "$100+"][b]
    wr = wn / n
    print(f"  {lab}: n={n} win {wr:.1%} avgVWAP {pxs/n:.3f} win-ask {wr - pxs/n:+.3f}")
print(f"--- R2 frozen (dist<$25, VWAP<=0.15): n={r2['n']} wins={r2['wins']} PnL=${r2['pnl']:+.2f}")
for name, e in early.items():
    if e["n"]:
        print(f"--- {name}: n={e['n']} win%={100*e['wins']/e['n']:.1f} avgVWAP={e['px']/e['n']:.4f} win-ask={(e['wins']/e['n'] - e['px']/e['n']):+.3f} PnL=${e['pnl']:+.2f}")
    else:
        print(f"--- {name}: n=0")
