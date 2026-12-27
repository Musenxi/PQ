#!/usr/bin/env python3
"""PF 15m + BNB 5m frozen forward test evaluator.

Spec: ~/workspace/pf-study/pf_15m_bnb_forward_spec.md (frozen 2026-12-19).
Same rule shape as pf_t180_forward.py, per market separately:
sample windows start >= 1797687240, evaluate T+180, |dist| filter
(BTC/ETH $10, BNB 2.1bps), buy leader, $5 VWAP in [0.10, 0.85],
PF taker fees deducted, official endPrice settlement.
Pass bar per market: n >= 600, win-ask >= +0.028, PnL > 0.
Parser includes the 2026-12-20 spliced-line recovery.

2026-12-24 freshness amendment (see spec): the snapshot must arrive within
MAX_LATE seconds of start+T and the spot used must be at most MAX_SPOT_AGE
seconds old, otherwise the window is not counted. The recorder slept most
of the time after 2026-12-18, so 85% of the 15m "T+180" trades were really
entered at T+300..T+605. 15m samples restart at AMEND_START.
"""
import json, bisect, gzip, glob, math, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pf_official import official_prices

FREEZE_START = 1797687240  # 2026-12-19 13:34 UTC deployment
T = 180
MAX_LATE = 5.0       # s after start+T
MAX_SPOT_AGE = 5.0   # s before the snapshot
AMEND_START = 1798099200  # 2026-12-24 08:00 UTC, 15m legs restart here

MARKETS = {
    "btc-updown-15m-": dict(dur=900, sym=(None, "BTCUSDT"), dist=lambda s: 10.0, start=AMEND_START),
    "eth-updown-15m-": dict(dur=900, sym=("ETHUSDT",), dist=lambda s: 0.00021 * s, start=AMEND_START),
    "bnb-updown-5m-": dict(dur=300, sym=("BNBUSDT",), dist=lambda s: 0.00021 * s),
}

FILES = sorted(glob.glob("/home/hatch/workspace/pf-recorder/data/pfbook-*.jsonl*"))
FILES = [p for p in FILES if not (p.endswith(".gz") and p[:-3] in FILES)]  # dedupe .jsonl+.gz
# only files that can contain post-freeze rows (freeze is 2026-12-19)
FILES = [p for p in FILES if p.rsplit("pfbook-", 1)[1][:10] >= "2026-12-19"]

spots = {k: [] for k in MARKETS}
official = {}
windows = {k: set() for k in MARKETS}
cand = {}
last_spot_t = 0.0
bad_lines = recovered = skipped_fragments = 0
_decoder = json.JSONDecoder()

def line_objects(l):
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
                t = float(r["_recv"])
                if t > last_spot_t:
                    last_spot_t = t
                if t < FREEZE_START - 600:
                    continue
                for pref, cfg in MARKETS.items():
                    if r.get("sym") in cfg["sym"]:
                        spots[pref].append((t, float(r["p"])))
            else:
                slug = r.get("slug") or ""
                pref = next((k for k in MARKETS if slug.startswith(k)), None)
                if pref is None:
                    continue
                try:
                    w = int(slug.rsplit("-", 1)[1])
                except ValueError:
                    continue
                if w < MARKETS[pref].get("start", FREEZE_START):
                    continue
                if r.get("type") == "book":
                    windows[pref].add(slug)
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
for pref, cfg in MARKETS.items():
    sp_list = sorted(spots[pref])
    st = [s[0] for s in sp_list]
    sp = [s[1] for s in sp_list]
    def spot_le(t, st=st, sp=sp):
        i = bisect.bisect_right(st, t) - 1
        return sp[i] if i >= 0 else None
    def spot_fresh(t, st=st, sp=sp):
        i = bisect.bisect_right(st, t) - 1
        return sp[i] if i >= 0 and t - st[i] <= MAX_SPOT_AGE else None
    n_stale = 0
    n_windows = n = wins = 0
    px_sum = pnl_sum = 0.0
    trades = []  # (slug, up, avg, strike, fallback_win_up or None)
    for slug in windows[pref]:
        w = int(slug.rsplit("-", 1)[1])
        end = w + cfg["dur"]
        if end > now - 5:
            continue
        n_windows += 1
        off_s, off_e = official.get(slug, (None, None))
        strike = off_s if off_s is not None else spot_le(w + 2)
        if strike is None:
            continue
        # Settlement from official endPrice (fetched after the loop).
        # Spot fallback only if the last spot is within 30s of window end;
        # a stale spot minutes before end is NOT settlement (2026-12-20 fix).
        fb_win_up = None
        _i = bisect.bisect_right(st, end) - 1
        if _i >= 0 and end - st[_i] <= 30:
            fb_win_up = sp[_i] > strike
        c = cand.get(slug)
        if c is None or c[0] - (w + T) > MAX_LATE:
            n_stale += 1
            continue
        recv, asks, bids = c
        spot_now = spot_fresh(recv)
        if spot_now is None:
            n_stale += 1
            continue
        dist = spot_now - strike
        if abs(dist) < cfg["dist"](strike):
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
    print(f"{pref.rstrip('-')}: settlement official={n_official} "
          f"fresh-spot-fallback={n_fallback} ungraded-skipped={n_ungraded}")
    name = pref.rstrip("-")
    print(f"{name}: completed windows with books: {n_windows}  "
          f"(no fresh T+{T} snapshot, not counted: {n_stale})")
    if n == 0:
        print(f"{name}: trades: 0")
    else:
        wr = wins / n
        av = px_sum / n
        wa = wr - av
        se = math.sqrt(wr * (1 - wr) / n)
        print(f"{name}: trades: {n}  wins: {wins}  win%: {wr:.3f}  avg VWAP: {av:.4f}")
        print(f"{name}: win-ask: {wa:+.4f}  (SE {se:.4f}, z {wa/se:+.2f})")
        print(f"{name}: PnL: {pnl_sum:+.2f}  PnL/trade: {pnl_sum/n:+.3f}  ($5 caliber, fees deducted)")
        print(f"{name}: pass bar: n>=600, win-ask>=+0.028, PnL>0 -> "
              f"{'PASS' if (n >= 600 and wa >= 0.028 and pnl_sum > 0) else 'not yet / FAIL at bar'}")
print(f"parser: bad lines {bad_lines}, recovered objects {recovered}, "
      f"skipped fragments {skipped_fragments}")
print("DONE")
