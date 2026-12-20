#!/usr/bin/env python3
"""PF maker-line feasibility scan: spread / depth / quote stability on BTC 5m books.
Reads recorder jsonl (gz ok). Book rows carry the Up ladder; Down mirrors.
We approximate the tradable book from best bid/ask fields if present, else ladder."""
import gzip, json, sys, statistics as st
from collections import defaultdict

FILES = sys.argv[1:]
spreads, depths_bid, depths_ask, mids = [], [], [], []
n_book = 0
per_window_rows = defaultdict(int)

def openf(p):
    return gzip.open(p, "rt") if p.endswith(".gz") else open(p)

for path in FILES:
    with openf(path) as f:
        for line in f:
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("type") != "book":
                continue
            slug = r.get("slug", "")
            if not slug.startswith("btc-updown-5m-"):
                continue
            n_book += 1
            per_window_rows[slug] += 1
            # recorder stores best bid/ask per outcome in cat snapshot; book rows hold ladders
            bids = r.get("bids") or []
            asks = r.get("asks") or []
            if not bids or not asks:
                continue
            bb = float(bids[0][0]); ba = float(asks[0][0])
            if ba <= bb or ba > 1 or bb < 0:
                continue
            spreads.append(ba - bb)
            mids.append((ba + bb) / 2)
            depths_bid.append(float(bids[0][1]) * bb)
            depths_ask.append(float(asks[0][1]) * ba)

def q(v, ps=(0.1, 0.25, 0.5, 0.75, 0.9)):
    v = sorted(v)
    return {p: round(v[int(p * (len(v) - 1))], 4) for p in ps}

print(f"book rows (BTC): {n_book}, usable: {len(spreads)}, windows: {len(per_window_rows)}")
if spreads:
    print("spread quantiles:", q(spreads))
    print("spread == 0.01 share:", round(sum(1 for s in spreads if s <= 0.0101) / len(spreads), 3))
    print("spread <= 0.02 share:", round(sum(1 for s in spreads if s <= 0.0201) / len(spreads), 3))
    print("best-bid depth $ quantiles:", q(depths_bid))
    print("best-ask depth $ quantiles:", q(depths_ask))
    print("mid quantiles:", q(mids))
    # rebate math: maker earns 25% of taker fee; taker fee = 2% * min(p,1-p) per share.
    # per $1 of volume at mid p, shares = 1/p (buy side). rebate per $1 notional ~ 0.25*0.02*min(p,1-p)/p
    import statistics
    reb = [0.25 * 0.02 * min(m, 1 - m) / m for m in mids if 0.05 < m < 0.95]
    print("rebate per $1 filled notional: median", round(statistics.median(reb), 5),
          "-> per $10k filled:", round(statistics.median(reb) * 10000, 2), "USD")
