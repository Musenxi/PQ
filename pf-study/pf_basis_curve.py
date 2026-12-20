#!/usr/bin/env python3
"""PredictFun basis curve from the forward recorder.

For each completed BTC 5m window: point-to-point winner from Binance spot
(price-to-beat proxy = spot at w+2, final = spot at w+298), and the lagging
side's $5-VWAP from the PF book snapshot nearest T-30. Buckets by |dist|.
Also reports the FROZEN R2 subset (dist <$25 and lagging VWAP <= 0.15).
Usage: pf_basis_curve.py [--out json_path]
"""
import bisect
import glob
import gzip
import json
import sys

DATA = "/home/hatch/workspace/pf-recorder/data"
BUCKETS = [(0, 10), (10, 25), (25, 50), (50, 100), (100, 200), (200, 10 ** 9)]


def read_rows():
    for path in sorted(glob.glob(DATA + "/pfbook-*.jsonl*")):
        opener = gzip.open if path.endswith(".gz") else open
        with opener(path, "rt") as f:
            for line in f:
                line = line.strip()
                if line:
                    yield json.loads(line)


def vwap(ladder, usd):
    cost = shares = 0.0
    for p, sz in ladder:
        if p <= 0:
            continue
        take = min(sz, (usd - cost) / p)
        if take <= 0:
            break
        cost += take * p
        shares += take
        if cost >= usd - 1e-9:
            break
    return (cost / shares) if shares and cost >= usd - 1e-9 else None


def main():
    spots = []
    books = {}
    for r in read_rows():
        if r["type"] == "spot":
            # BTC-only: ETH spot rows (sym "ETHUSDT", added 2026-12-05) must
            # not enter the BTC strike/dist series, else strikes/distances
            # mix ~$3k ETH prints into ~$90k BTC windows.
            if r.get("sym") == "ETHUSDT":
                continue
            spots.append((float(r["_recv"]), float(r["p"])))
        elif r["type"] == "book":
            # BTC-only: eth-updown-5m slugs share the same 5m grid.
            if not str(r["slug"]).startswith("btc-updown-5m-"):
                continue
            books.setdefault(r["slug"], []).append(r)
    spots.sort()
    st = [s[0] for s in spots]
    now = spots[-1][0] if spots else 0

    def spot_at(t):
        i = bisect.bisect_left(st, t)
        cands = [spots[j] for j in (i - 1, i) if 0 <= j < len(spots)]
        return min(cands, key=lambda s: abs(s[0] - t))[1] if cands else None

    wins = []
    for slug, bs in sorted(books.items()):
        w = int(slug.rsplit("-", 1)[1])
        end = w + 300
        if end > now - 5:
            continue
        strike, final = spot_at(w + 2), spot_at(end - 2)
        if strike is None or final is None:
            continue
        winner_up = final > strike
        bs.sort(key=lambda r: abs(float(r["_recv"]) - (end - 30)))
        snap = bs[0]
        if abs(float(snap["_recv"]) - (end - 30)) > 12:
            continue
        s30 = spot_at(end - 30)
        if s30 is None:
            continue
        dist = s30 - strike
        lag_up = dist < 0
        ladder = snap["asks"] if lag_up else [[1 - p, sz] for p, sz in snap["bids"]]
        px = vwap(ladder, 5.0)
        if px is None:
            continue
        won = winner_up if lag_up else not winner_up
        wins.append({"slug": slug, "dist": dist, "vwap": px, "won": won})

    out = {"n_windows": len(wins), "buckets": {}, "r2_frozen": {}, "band_25": {}}
    for lo, hi in BUCKETS:
        sub = [x for x in wins if lo <= abs(x["dist"]) < hi]
        if not sub:
            continue
        out["buckets"][f"{lo}-{hi}"] = {
            "n": len(sub),
            "win_rate": sum(x["won"] for x in sub) / len(sub),
            "avg_vwap": sum(x["vwap"] for x in sub) / len(sub),
            "win_minus_vwap": sum(x["won"] - x["vwap"] for x in sub) / len(sub),
        }
    for name, pred in (("band_25", lambda x: abs(x["dist"]) < 25),
                       ("r2_frozen", lambda x: abs(x["dist"]) < 25 and x["vwap"] <= 0.15)):
        sub = [x for x in wins if pred(x)]
        if not sub:
            out[name] = {"n": 0}
            continue
        # PF fee: 2% * min(p, 1-p) per share; $5 stake -> shares = 5/p
        pnls = []
        for x in sub:
            p = x["vwap"]
            fee = (5.0 / p) * 0.02 * min(p, 1 - p)
            pnls.append((5.0 / p - 5.0 - fee) if x["won"] else (-5.0 - fee))
        out[name] = {
            "n": len(sub),
            "win_rate": sum(x["won"] for x in sub) / len(sub),
            "avg_vwap": sum(x["vwap"] for x in sub) / len(sub),
            "win_minus_vwap": sum(x["won"] - x["vwap"] for x in sub) / len(sub),
            "mean_pnl_per_trade": sum(pnls) / len(pnls),
            "total_pnl": sum(pnls),
        }
    # Mirage audit (Dec 6 lesson, same species as E1's fake trades): sub-0.10
    # entries are stale/stub quotes a live order cannot transact at through
    # the speed bump. Judge R2 on the CLEAN subset; headline stays for transparency.
    r2_all = [x for x in wins if abs(x["dist"]) < 25 and x["vwap"] <= 0.15]
    mirage = [x for x in r2_all if x["vwap"] < 0.10]
    clean = [x for x in r2_all if x["vwap"] >= 0.10]
    def _pnl(x):
        p = x["vwap"]; fee = (5.0 / p) * 0.02 * min(p, 1 - p)
        return (5.0 / p - 5.0 - fee) if x["won"] else (-5.0 - fee)
    out["r2_mirage_audit"] = {
        "n_mirage_below_0.10": len(mirage),
        "mirage_wins": sum(x["won"] for x in mirage),
        "mirage_total_pnl": sum(_pnl(x) for x in mirage),
    }
    if clean:
        out["r2_frozen_clean"] = {
            "n": len(clean),
            "win_rate": sum(x["won"] for x in clean) / len(clean),
            "avg_vwap": sum(x["vwap"] for x in clean) / len(clean),
            "win_minus_vwap": sum(x["won"] - x["vwap"] for x in clean) / len(clean),
            "mean_pnl_per_trade": sum(_pnl(x) for x in clean) / len(clean),
            "total_pnl": sum(_pnl(x) for x in clean),
        }
    else:
        out["r2_frozen_clean"] = {"n": 0}
    path = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else \
        "/home/hatch/workspace/pf-study/pf_basis_curve.json"
    with open(path, "w") as f:
        json.dump(out, f, indent=1)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
