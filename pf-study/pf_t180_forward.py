#!/usr/bin/env python3
"""PF T+180 frozen forward test evaluator.

Spec: ~/workspace/pf-study/pf_t180_forward_spec.md (frozen 2026-12-11).
Logic identical to pf_book_speed.py PART 2 at T=180, restricted to BTC 5m
windows with start >= FREEZE_START (out-of-sample only).
Pass bar (pre-registered): n >= 900, win-ask >= +0.028, PnL > 0.

2026-12-13: rewritten streaming (memory only). The original loaded every
recorder row into RAM and OOM-killed at ~2 days of sample; at the
2026-12-18 read it would not have run at all. Rule, filters, fees and
settlement are unchanged: per window only the first book snapshot with
_recv >= start+180 is retained (the original sorted all snapshots and
took exactly that one), spots/official prices are kept as before.
Original kept at pf_t180_forward.py.bak-20261213.

2026-12-20: parser repair only, rules unchanged. Since the 2026-12-19
recorder extension (15m/BNB), some lines contain concatenated or spliced
JSON objects (interleaved writes) and spot rows include BNBUSDT, which
the old sym != ETHUSDT filter would have mixed into BTC spots. The
parser now recovers every complete JSON object per line, skips
unrecoverable fragments, and keeps BTC spots only (sym absent/BTCUSDT,
as before the extension). Pre-repair copy: .bak-20261220.
"""
import json, bisect, gzip, glob, math
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pf_official import official_prices

FREEZE_START = 1796963700  # 2026-12-11 04:35 UTC, first window after approval
T = 180

FILES = sorted(glob.glob("/home/hatch/workspace/pf-recorder/data/pfbook-*.jsonl*"))
FILES = [p for p in FILES if not (p.endswith(".gz") and p[:-3] in FILES)]  # dedupe .jsonl+.gz
spots = []
official = {}
windows = set()   # freeze BTC slugs with at least one book row
cand = {}         # slug -> (recv, asks, bids) earliest snapshot >= start+T
last_spot_t = 0.0
bad_lines = recovered = skipped_fragments = 0
_decoder = json.JSONDecoder()

def line_objects(l):
    """Yield every complete JSON object in a recorder line.

    Normal lines hold one object. Since 2026-12-19 some lines hold
    concatenated or spliced objects; recover each complete one and
    count the rest as skipped fragments.
    """
    global bad_lines, recovered, skipped_fragments
    try:
        yield json.loads(l)
        return
    except Exception:
        pass
    bad_lines += 1
    starts = []
    i = l.find('{"_recv"')
    while i != -1:
        starts.append(i)
        i = l.find('{"_recv"', i + 1)
    if not starts:
        skipped_fragments += 1
        return
    for s in starts:
        try:
            obj, _ = _decoder.raw_decode(l[s:])
        except Exception:
            skipped_fragments += 1
            continue
        recovered += 1
        yield obj

for p in FILES:
    op = gzip.open if p.endswith(".gz") else open
    with op(p, "rt", errors="replace") as f:
        for l in f:
          for r in line_objects(l):
            if not isinstance(r, dict):
                continue
            if r.get("type") == "spot":
                if r.get("sym") in (None, "BTCUSDT"):
                    t = float(r["_recv"])
                    if t > last_spot_t:
                        last_spot_t = t
                    if t >= FREEZE_START - 600:
                        spots.append((t, float(r["p"])))
            elif (r.get("slug") or "").startswith("btc-updown-5m-"):
                slug = r.get("slug") or ""
                if not slug.startswith("btc-updown-5m-"):
                    continue
                try:
                    w = int(slug.rsplit("-", 1)[1])
                except ValueError:
                    continue
                if w < FREEZE_START:
                    continue
                if r.get("type") == "book":
                    windows.add(slug)
                    recv = float(r["_recv"])
                    if recv >= w + T:
                        prev = cand.get(slug)
                        if prev is None or recv < prev[0]:
                            cand[slug] = (recv, r.get("asks"), r.get("bids"))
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
    for lvl in ladder or []:
        if not isinstance(lvl,(list,tuple)) or len(lvl)<2: continue
        p, sz = lvl[0], lvl[1]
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
n_windows = n = wins = 0
px_sum = pnl_sum = 0.0
trades = []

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
    # Settlement from official endPrice (fetched after the loop); spot
    # fallback only within 30s of window end (2026-12-20 grading fix --
    # recorder cat rows never carry endPrice, stale-spot fallback graded
    # 15m windows on spot minutes before end and inflated win rates).
    fb_win_up = None
    _i = bisect.bisect_right(st, end) - 1
    if _i >= 0 and end - st[_i] <= 30:
        fb_win_up = sp[_i] > strike
    c = cand.get(slug)
    if c is None:
        continue
    recv, asks, bids = c
    spot_now = spot_le(recv)
    if spot_now is None:
        continue
    dist = spot_now - strike
    if abs(dist) < 10:
        continue
    up = dist > 0
    ladder = asks if up else [[1 - lvl[0], lvl[1]] for lvl in (bids or []) if isinstance(lvl,(list,tuple)) and len(lvl)>=2]
    avg = buy_vwap(ladder, 5.0)
    if avg is None or avg > 0.85 or avg < 0.10:
        continue
    trades.append((slug, up, avg, fb_win_up))

off_map = official_prices([t[0] for t in trades])
n_official = n_fallback = n_ungraded = 0
for slug, up, avg, fb_win_up in trades:
    if slug in off_map:
        s0, e0 = off_map[slug]
        win_pay = 1.0 if e0 > s0 else (0.0 if e0 < s0 else 0.5)
        win_up = e0 > s0
        n_official += 1
    elif fb_win_up is not None:
        win_up = fb_win_up
        win_pay = 1.0 if win_up else 0.0
        n_fallback += 1
    else:
        n_ungraded += 1
        continue
    shares = 5.0 / (avg + fee(avg))
    pnl = shares * (win_pay if up else 1.0 - win_pay) - 5.0
    n += 1
    wins += 1 if (up == win_up) else 0
    px_sum += avg
    pnl_sum += pnl
print(f"settlement official={n_official} fresh-spot-fallback={n_fallback} "
      f"ungraded-skipped={n_ungraded}")

print(f"frozen forward sample: windows>={FREEZE_START}, completed with books: {n_windows}")
if n == 0:
    print("trades: 0 (sample just started)")
else:
    wr = wins / n
    av = px_sum / n
    wa = wr - av
    se = math.sqrt(wr * (1 - wr) / n)
    print(f"trades: {n}  wins: {wins}  win%: {wr:.3f}  avg VWAP: {av:.4f}")
    print(f"win-ask: {wa:+.4f}  (SE {se:.4f}, z {wa/se:+.2f})")
    print(f"PnL: {pnl_sum:+.2f}  PnL/trade: {pnl_sum/n:+.3f}  ($5 caliber, fees deducted)")
    print(f"pass bar: n>=900, win-ask>=+0.028, PnL>0 -> "
          f"{'PASS' if (n >= 900 and wa >= 0.028 and pnl_sum > 0) else 'not yet / FAIL at bar'}")
print(f"parser: bad lines {bad_lines}, recovered objects {recovered}, "
      f"skipped fragments {skipped_fragments}")
print("DONE")
