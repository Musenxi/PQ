#!/usr/bin/env python3
"""PF BTC 5m: book run-speed AND signal quality by entry offset.

Data: ~/workspace/pf-recorder/data/pfbook-*.jsonl(.gz) — recorder rows
{type: cat|book|spot}. Book rows carry the UP ladder; Down mirrors
(down_ask = 1 - up_bid). Conventions copied from pf_exit_backtest.py
(spot_le, buy_vwap, ask_ladder, official startPrice strike, fee).

PART 1 — book speed after a momentum trigger, per offset T:
  trigger snapshot = first book snapshot with _recv >= start+T.
  dist = (last BTC spot <= trigger time) - strike; no trigger if
  |dist| < 10. Leading side = Up if dist > 0 else Down.
  v0  = $1-VWAP of buying the leading side at the trigger snapshot.
  v5/v10 = same side's $1-VWAP at first snapshot >= trigger+5s/+10s
  (within the window, _recv <= start+300).
  run = v_later - v0; a run > 0.03*v0 blows through a 300bps
  slippage tolerance during PF's speed bump. No 0.85 cap here:
  this measures book speed, not strategy entries.

PART 2 — signal quality per offset (the E1 rule evaluated at T):
  same trigger; buy the leading side at $5-VWAP, skip if ladder
  cannot absorb $5 or VWAP > 0.85. shares = 5/(vwap + fee(vwap)),
  fee(p) = 0.02*min(p, 1-p). Hold to settlement.
  Winner: official variantData.endPrice vs startPrice if present
  (exact tie -> 0.5 payout), else last spot <= start+300 vs strike.
  win-ask = win rate - avg entry VWAP (prior-run convention).

Sample caveat: ~500 windows / ~2.5 days / one regime. A sweep
winner is a hypothesis, not a verdict. Measurement only.
"""
import json, bisect, gzip, glob, collections, statistics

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

def buy_vwap(ladder, usd):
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

def ask_ladder(snap, up):
    return snap["asks"] if up else [[1 - p, sz] for p, sz in snap["bids"]]

now = st[-1] if st else 0
OFFSETS = (30, 45, 60, 75, 90, 120, 150, 180)
speed = {T: {"v0": [], "run5": [], "run10": [], "exc5": 0, "exc10": 0}
         for T in OFFSETS}
qual = {T: {"n": 0, "wins": 0, "px": 0.0, "pnl": 0.0} for T in OFFSETS}
n_windows = 0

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
    times = [float(s["_recv"]) for s in bs]
    for T in OFFSETS:
        ti = bisect.bisect_left(times, w + T)
        if ti >= len(bs):
            continue
        trig = bs[ti]
        t0 = times[ti]
        spot_now = spot_le(t0)
        if spot_now is None:
            continue
        dist = spot_now - strike
        if abs(dist) < 10:
            continue
        up = dist > 0
        ladder = ask_ladder(trig, up)
        # --- part 1: book speed ($1-VWAP, no cap) ---
        v0 = buy_vwap(ladder, 1.0)
        if v0 is not None:
            S = speed[T]
            S["v0"].append(v0)
            for key, lag in (("run5", 5.0), ("run10", 10.0)):
                j = bisect.bisect_left(times, t0 + lag, lo=ti + 1)
                if j >= len(bs) or times[j] > end:
                    continue
                vv = buy_vwap(ask_ladder(bs[j], up), 1.0)
                if vv is None:
                    continue
                run = vv - v0
                S[key].append(run)
                if run > 0.03 * v0:
                    S["exc5" if key == "run5" else "exc10"] += 1
        # --- part 2: signal quality (E1 rule at T, $5-VWAP, cap 0.85) ---
        avg = buy_vwap(ladder, 5.0)
        if avg is None or avg > 0.85:
            continue
        if avg < 0.10:
            continue  # mirage-quote filter (2026-12-06): leader priced in cents at a big lead = stale/stub ladder, unexecutable live
        shares = 5.0 / (avg + fee(avg))
        pnl = shares * (win_pay if up else 1.0 - win_pay) - 5.0
        Q = qual[T]
        Q["n"] += 1
        Q["wins"] += 1 if (up == win_up) else 0
        Q["px"] += avg
        Q["pnl"] += pnl

def med(xs):
    return statistics.median(xs) if xs else float("nan")

def mean(xs):
    return statistics.mean(xs) if xs else float("nan")

print(f"files: {[f.rsplit('/', 1)[1] for f in FILES]}")
print(f"completed BTC windows with books: {n_windows}")
print("\n=== PART 1: book run-speed by offset ($1-VWAP, leading side) ===")
print(f"{'T':>5} {'trig':>5} {'med v0':>7} {'med run5':>9} {'mean run5':>10} "
      f"{'>3% @5s':>8} {'med run10':>10} {'mean run10':>11} {'>3% @10s':>9}")
for T in OFFSETS:
    S = speed[T]
    n5, n10 = len(S["run5"]), len(S["run10"])
    f5 = f"{S['exc5']/n5:.1%}" if n5 else "n/a"
    f10 = f"{S['exc10']/n10:.1%}" if n10 else "n/a"
    print(f"{T:>4}s {len(S['v0']):>5} {med(S['v0']):>7.3f} {med(S['run5']):>+9.4f} "
          f"{mean(S['run5']):>+10.4f} {f5:>8} {med(S['run10']):>+10.4f} "
          f"{mean(S['run10']):>+11.4f} {f10:>9}")

print("\n=== PART 2: signal quality by offset (E1 rule at T, $5 stake, hold) ===")
print(f"{'T':>5} {'trades':>6} {'win%':>6} {'avg VWAP':>9} {'win-ask':>8} "
      f"{'total PnL':>10} {'PnL/trade':>10}")
for T in OFFSETS:
    Q = qual[T]
    if not Q["n"]:
        print(f"{T:>4}s {0:>6}  -")
        continue
    wr = Q["wins"] / Q["n"]
    av = Q["px"] / Q["n"]
    print(f"{T:>4}s {Q['n']:>6} {wr:>6.3f} {av:>9.4f} {wr - av:>+8.3f} "
          f"{Q['pnl']:>+10.2f} {Q['pnl']/Q['n']:>+10.3f}")
print("DONE")

res = {}
for w, d in sorted(windows.items()):
    books = d["books"]
    if len(books) < 20: continue
    day = datetime.datetime.utcfromtimestamp(w).strftime("%Y-%m-%d")
    files_day = day
    off = cat_off.get(w)
    if off and off.get("startPrice"):
        strike = off["startPrice"]
    else:
        s0 = spot_le(spot_ts, spot_px, w + 2)
        if s0 is None: continue
        strike = s0
    res[w] = {}
    for T in (60, 150):
        tt = w + T
        bs = None
        for b in books:
            if b["_recv"] <= tt: bs = b
            else: break
        if bs is None: continue
        sp = spot_le(spot_ts, spot_px, tt)
        if sp is None: continue
        dist = sp - strike
        if abs(dist) < 10: continue
        up = dist > 0
        avg = buy_vwap(ask_ladder(bs, up), 5.0)
        if avg is None or avg > 0.85 or avg < 0.10: continue
        res[w][T] = (up, avg)
# settlements
settled = {}
for w, d in res.items():
    if not d: continue
    off = cat_off.get(w)
    if off and off.get("endPrice") is not None:
        wp = off["endPrice"]
    else:
        wp = spot_le(spot_ts, spot_px, w + 298)
    if wp is None: continue
    off2 = cat_off.get(w)
    st = off2["startPrice"] if off2 and off2.get("startPrice") else spot_le(spot_ts, spot_px, w + 2)
    settled[w] = (wp > st)
def pnl_of(up, avg, win_up):
    sh = 5.0 / (avg + fee(avg))
    return sh * (1.0 if up == win_up else 0.0) - 5.0
both = [w for w in settled if 60 in res[w] and 150 in res[w]]
only60 = [w for w in settled if 60 in res[w] and 150 not in res[w]]
only150 = [w for w in settled if 150 in res[w] and 60 not in res[w]]
p60_both = sum(pnl_of(*res[w][60], settled[w]) for w in both)
p150_both = sum(pnl_of(*res[w][150], settled[w]) for w in both)
p60_only = sum(pnl_of(*res[w][60], settled[w]) for w in only60)
p150_only = sum(pnl_of(*res[w][150], settled[w]) for w in only150)
wr60_only = sum(1 for w in only60 if res[w][60][0] == settled[w]) / max(len(only60), 1)
print(f"both-traded windows: {len(both)}  PnL@60 {p60_both:+.2f}  PnL@150 {p150_both:+.2f}  diff(150-60) {p150_both - p60_both:+.2f}")
print(f"only-60 windows: {len(only60)}  PnL@60 {p60_only:+.2f}  win rate {wr60_only:.3f}  (these are forfeited by switching to 150)")
print(f"only-150 windows: {len(only150)}  PnL@150 {p150_only:+.2f}")
print(f"strategy totals: T+60 = {p60_both + p60_only:+.2f} over {len(both) + len(only60)} trades | T+150 = {p150_both + p150_only:+.2f} over {len(both) + len(only150)} trades")
print("DONE")
