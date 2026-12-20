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
VARIANTS = ["HOLD", "TP85", "TP90", "TP95", "SL30", "TP90+SL30", "TIME120"]
agg = {v: {"pnl": 0.0, "exits": 0} for v in VARIANTS}
dtrades = []  # (abs_dist, won, entry_vwap, hold_pnl)
n_trades = n_windows = wins = 0
px_sum = 0.0

for slug, bs in books.items():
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
    # --- entry ---
    entry_i = None
    for i, s in enumerate(bs):
        if float(s["_recv"]) >= w + 60:
            entry_i = i
            break
    if entry_i is None:
        continue
    snap = bs[entry_i]
    spot_now = spot_le(float(snap["_recv"]))
    if spot_now is None:
        continue
    dist = spot_now - strike
    if abs(dist) < 10:
        continue
    up = dist > 0
    avg = buy_vwap(ask_ladder(snap, up))
    if avg is None or avg > 0.85:
        continue
    shares = 5.0 / (avg + fee(avg))
    n_trades += 1
    px_sum += avg
    won = (up == win_up)
    wins += won
    hold_pnl = shares * (win_pay if up else 1.0 - win_pay) - 5.0
    # --- exit scan ---
    exit_at = {}   # variant -> pnl (None = not triggered yet)
    pending = set(VARIANTS) - {"HOLD"}
    for s in bs[entry_i + 1:]:
        if not pending:
            break
        t = float(s["_recv"])
        sv = sell_vwap(bid_ladder(s, up), shares)
        if sv is None:
            continue
        pnl = shares * sv - shares * fee(sv) - 5.0
        for v in list(pending):
            trig = (
                (v == "TP85" and sv >= 0.85) or
                (v == "TP90" and sv >= 0.90) or
                (v == "TP95" and sv >= 0.95) or
                (v == "SL30" and sv <= 0.30) or
                (v == "TP90+SL30" and (sv >= 0.90 or sv <= 0.30)) or
                (v == "TIME120" and t >= w + 180)
            )
            if trig:
                exit_at[v] = pnl
                pending.discard(v)
    agg["HOLD"]["pnl"] += hold_pnl
    dtrades.append((abs(dist), won, avg, hold_pnl))
    for v in VARIANTS[1:]:
        if v in exit_at:
            agg[v]["pnl"] += exit_at[v]
            agg[v]["exits"] += 1
        else:
            agg[v]["pnl"] += hold_pnl

print(f"files: {[f.rsplit('/',1)[1] for f in FILES]}")
print(f"completed BTC windows with books: {n_windows}")
print(f"E1 trades entered: {n_trades}")
if n_trades:
    print(f"HOLD baseline: win rate {wins/n_trades:.3f}, avg entry VWAP {px_sum/n_trades:.4f}")
    print(f"{'variant':<11} {'n':>4} {'exits':>5} {'total PnL':>10} {'PnL/trade':>10} {'delta vs HOLD':>13}")
    base = agg["HOLD"]["pnl"]
    for v in VARIANTS:
        a = agg[v]
        print(f"{v:<11} {n_trades:>4} {a['exits'] if v != 'HOLD' else '-':>5} "
              f"{a['pnl']:>+10.2f} {a['pnl']/n_trades:>+10.3f} {a['pnl']-base:>+13.2f}")

print("\nHOLD trades by |dist| bucket:")
buckets = [(10, 25), (25, 50), (50, 100), (100, 200), (200, 1e9)]
for lo, hi in buckets:
    bt = [t for t in dtrades if lo <= t[0] < hi]
    if not bt:
        continue
    n = len(bt)
    wr = sum(1 for t in bt if t[1]) / n
    ap = sum(t[2] for t in bt) / n
    print(f"|dist| {lo:>3.0f}-{hi if hi < 1e8 else '+':>4}: n={n:>3}  win {wr:.3f}  avgPx {ap:.3f}  win-ask {wr - ap:>+6.3f}  PnL {sum(t[3] for t in bt):>+8.2f}")


print("\nAUDIT |dist|>=100:")
big = sorted([t for t in dtrades if t[0] >= 100], key=lambda t: -t[3])
print("n:", len(big), "total PnL:", round(sum(t[3] for t in big), 2))
print("top5 PnL:", [round(t[3], 1) for t in big[:5]], " top5 share:", round(sum(t[3] for t in big[:5]) / max(sum(t[3] for t in big), 0.01), 3))
for lo, hi in [(0.50, 0.65), (0.65, 0.75), (0.75, 0.86)]:
    bt = [t for t in big if lo <= t[2] < hi]
    if bt:
        n = len(bt); wr = sum(1 for t in bt if t[1]) / n
        print(f"price {lo}-{hi}: n={n} win {wr:.3f} PnL {sum(t[3] for t in bt):+.2f}")
b2 = [t for t in dtrades if 100 <= t[0] < 200]
print("100-200 only: n", len(b2), "PnL", round(sum(t[3] for t in b2), 2), "PnL/trade", round(sum(t[3] for t in b2) / len(b2), 3))

print("DONE")
