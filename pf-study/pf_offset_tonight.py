#!/usr/bin/env python3
"""PF E1: HOLD-to-settlement vs intra-window EXIT rules, on PF's OWN book.

Data: ~/workspace/pf-recorder/data/pfbook-*.jsonl(.gz) — recorder rows
{type: cat|book|spot}. Book rows carry the UP ladder; Down mirrors
(down_ask = 1 - up_bid, down_bid = 1 - up_ask).

Entry (frozen E1, same as pf_early_eval.py conventions):
  strike = official variantData.startPrice if any cat row has it, else
           last BTC spot row <= start+2s.
  entry snapshot = first book snapshot with _recv >= start+60.
  dist = (last spot <= snapshot time) - strike; skip if |dist| < 10.
  Buy the leading side; $5-VWAP over its ask ladder (skip if the ladder
  cannot absorb $5 notional); skip if VWAP > 0.85.
  shares = 5 / (vwap + fee(vwap)), fee(p) = 0.02*min(p, 1-p)  -- the fee is
  prepaid by receiving fewer shares (prior-run convention).

Winner: official variantData.endPrice vs startPrice if any cat row has it
(exact tie -> 0.5 payout), else last spot <= start+300 vs strike.

Exits (same entered set; scan later snapshots in time order):
  sell_vwap = VWAP of selling the FULL position into the side's bid ladder
  (snapshot unusable if bid depth < position shares).
  exit PnL = shares*sell_vwap - shares*fee(sell_vwap) - 5.
  HOLD: shares*(1|0) - 5 at settlement.
  TP85/TP90/TP95: first snapshot with sell_vwap >= threshold, else hold.
  SL30: first snapshot with sell_vwap <= 0.30, else hold.
  TP90+SL30: whichever triggers first.
  TIME120: first snapshot with _recv >= start+180 (full exit possible), else hold.
"""
import json, bisect, gzip, glob, collections

FILES = sorted(glob.glob("/home/hatch/workspace/pf-recorder/data/pfbook-*.jsonl*"))
rows = []
for p in FILES:
    op = gzip.open if p.endswith(".gz") else open
    with op(p, "rt") as f:
        for l in f:
            rows.append(json.loads(l))

spots = sorted((float(r["_recv"]), float(r["p"]))
               for r in rows if r["type"] == "spot" and r.get("sym") != "ETHUSDT")
st = [s[0] for s in spots]
sp = [s[1] for s in spots]

def spot_le(t):
    i = bisect.bisect_right(st, t) - 1
    return sp[i] if i >= 0 else None

books = collections.defaultdict(list)
official = {}  # slug -> (startPrice, endPrice or None)
for r in rows:
    if r["type"] == "book" and r["slug"].startswith("btc-updown-5m-"):
        books[r["slug"]].append(r)
    elif r["type"] == "cat":
        slug = r.get("slug") or ""
        if not slug.startswith("btc-updown-5m-"):
            continue
        try:
            vd = (r.get("markets") or [{}])[0].get("variantData") or {}
        except Exception:
            vd = {}
        s0, s1 = vd.get("startPrice"), vd.get("endPrice")
        prev = official.get(slug, (None, None))
        official[slug] = (s0 if s0 is not None else prev[0],
                          s1 if s1 is not None else prev[1])
for slug in books:
    books[slug].sort(key=lambda r: float(r["_recv"]))

def fee(p):
    return 0.02 * min(p, 1 - p)

def buy_vwap(ladder, usd=5.0):
    spent = shares = 0.0
    for p, sz in ladder:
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

def sell_vwap(ladder, shares):
    got = proceeds = 0.0
    for p, sz in ladder:
        if p is None or sz is None or p <= 0:
            continue
        take = min(shares - got, sz)
        if take <= 0:
            break
        proceeds += take * p
        got += take
        if got >= shares - 1e-12:
            return proceeds / shares
    return None

def ask_ladder(snap, up):
    return snap["asks"] if up else [[1 - p, sz] for p, sz in snap["bids"]]

def bid_ladder(snap, up):
    return snap["bids"] if up else [[1 - p, sz] for p, sz in snap["asks"]]

now = st[-1] if st else 0

def entry_at(bs, w, strike, T):
    snap = None
    for s in bs:
        if float(s["_recv"]) <= w + T:
            snap = s
        else:
            break
    if snap is None:
        return None
    sp = spot_le(float(snap["_recv"]))
    if sp is None:
        return None
    dist = sp - strike
    if abs(dist) < 10:
        return None
    up = dist > 0
    avg = buy_vwap(ask_ladder(snap, up), 1.0)
    if avg is None or avg > 0.85 or avg < 0.10:
        return None
    return (up, avg)

def pnl_of(e, win_up):
    up, avg = e
    sh = 1.0 / (avg + fee(avg))
    return sh * (1.0 if up == win_up else 0.0) - 1.0

E = {}
LIVE_START = 1796467800
for slug, bs in books.items():
    w = int(slug.rsplit("-", 1)[1])
    if w < LIVE_START or w + 300 > now - 5:
        continue
    off_s, off_e = official.get(slug, (None, None))
    strike = off_s if off_s is not None else spot_le(w + 2)
    if strike is None:
        continue
    if off_s is not None and off_e is not None:
        win_up = off_e > off_s
    else:
        final = spot_le(w + 300)
        if final is None:
            continue
        win_up = final > strike
    e60 = entry_at(bs, w, strike, 60)
    e150 = entry_at(bs, w, strike, 150)
    if e60 or e150:
        E[w] = (e60, e150, win_up)

both = [w for w, (a, b, _) in E.items() if a and b]
only60 = [w for w, (a, b, _) in E.items() if a and not b]
only150 = [w for w, (a, b, _) in E.items() if b and not a]
p60b = sum(pnl_of(E[w][0], E[w][2]) for w in both)
p150b = sum(pnl_of(E[w][1], E[w][2]) for w in both)
p60o = sum(pnl_of(E[w][0], E[w][2]) for w in only60)
p150o = sum(pnl_of(E[w][1], E[w][2]) for w in only150)
wr60o = sum(1 for w in only60 if E[w][0][0] == E[w][2]) / max(len(only60), 1)
ap60b = sum(E[w][0][1] for w in both) / max(len(both), 1)
ap150b = sum(E[w][1][1] for w in both) / max(len(both), 1)
print(f"both n={len(both)}: PnL@60 {p60b:+.2f} (avgPx {ap60b:.3f}) | PnL@150 {p150b:+.2f} (avgPx {ap150b:.3f}) | diff {p150b - p60b:+.2f}")
print(f"only60 n={len(only60)}: PnL@60 {p60o:+.2f} winrate {wr60o:.3f} (forfeited by switching to 150)")
print(f"only150 n={len(only150)}: PnL@150 {p150o:+.2f}")
print(f"TOTALS: T+60 {p60b + p60o:+.2f} / {len(both) + len(only60)} trades | T+150 {p150b + p150o:+.2f} / {len(both) + len(only150)} trades")
print("DONE")
