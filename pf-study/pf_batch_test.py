#!/usr/bin/env python3
"""PF BTC 5m batch test (lizi: 多测测pf, 2026-12-13). In-sample, full
recorded sample, clean conventions ($5 VWAP, mirage >=0.10, fees deducted,
official settlement). Families:
 A leader price-band calibration at T+60/120/180
 B fair-gap model: fair=Phi(dist/(sigma*sqrt(tau))), gap>=0.03/0.05
 C near-strike tail: T-60/T-30, |dist|<10/15, lagging vs leading
 D book imbalance conditioning on leader buys at T+60
 E E1 split by trailing-vol tercile
All results reported; best-of-many caveat applies to anything positive.
"""
import json, bisect, gzip, glob, math
from collections import defaultdict

OFFSETS = (60, 120, 180, 240, 270)
FILES = sorted(glob.glob("/home/hatch/workspace/pf-recorder/data/pfbook-*.jsonl*"))
spots, official, windows, snap = [], {}, set(), {}
last_spot_t = 0.0
for p in FILES:
    op = gzip.open if p.endswith(".gz") else open
    with op(p, "rt") as f:
        for l in f:
            if '"type":"spot"' in l or '"type": "spot"' in l:
                r = json.loads(l)
                if r.get("sym") != "ETHUSDT":
                    t = float(r["_recv"]); last_spot_t = max(last_spot_t, t)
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
                            key = (slug, off); prev = snap.get(key)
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
st = [s[0] for s in spots]; sp = [s[1] for s in spots]
def spot_le(t):
    i = bisect.bisect_right(st, t) - 1
    return sp[i] if i >= 0 else None
def fee(p): return 0.02 * min(p, 1 - p)
def buy_vwap(ladder, usd=5.0):
    spent = shares = 0.0
    for p, sz in ladder or []:
        if p is None or sz is None or p <= 0: continue
        take = min(usd - spent, p * sz)
        if take <= 0: break
        shares += take / p; spent += take
        if spent >= usd - 1e-9: return spent / shares
    return None
def Phi(x): return 0.5 * (1 + math.erf(x / math.sqrt(2)))
def sigma_per_s(t_end):
    # trailing 900s, 10s grid log returns
    vals = [spot_le(t_end - 900 + 10 * i) for i in range(91)]
    if any(v is None for v in vals): return None
    rets = [math.log(vals[i+1] / vals[i]) for i in range(90)]
    m = sum(rets) / len(rets)
    var = sum((x - m) ** 2 for x in rets) / len(rets)
    return math.sqrt(var / 10.0)

stats = defaultdict(lambda: [0, 0, 0.0, 0.0])
def add(key, up, win_up, win_pay, avg):
    shares = 5.0 / (avg + fee(avg))
    pnl = shares * (win_pay if up else 1.0 - win_pay) - 5.0
    s = stats[key]; s[0] += 1; s[1] += 1 if up == win_up else 0
    s[2] += avg; s[3] += pnl

now = last_spot_t
e1_vol = []  # (sigma, up, win_up, win_pay, avg) for family E
n_windows = 0
for slug in windows:
    w = int(slug.rsplit("-", 1)[1]); end = w + 300
    if end > now - 5: continue
    n_windows += 1
    off_s, off_e = official.get(slug, (None, None))
    strike = off_s if off_s is not None else spot_le(w + 2)
    if strike is None: continue
    if off_s is not None and off_e is not None:
        win_pay = 1.0 if off_e > off_s else (0.0 if off_e < off_s else 0.5)
        win_up = off_e > off_s
    else:
        final = spot_le(end)
        if final is None: continue
        win_up = final > strike; win_pay = 1.0 if win_up else 0.0
    sig = sigma_per_s(w + 60)
    for off in OFFSETS:
        c = snap.get((slug, off))
        if c is None: continue
        recv, asks, bids = c
        spot_now = spot_le(recv)
        if spot_now is None: continue
        dist = spot_now - strike
        up_lead = dist > 0
        lad_lead = asks if up_lead else [[1-p, sz] for p, sz in (bids or [])]
        lad_lag = [[1-p, sz] for p, sz in (bids or [])] if up_lead else asks
        px_lead, px_lag = buy_vwap(lad_lead), buy_vwap(lad_lag)
        tau = max(end - recv, 1.0)
        # A: leader bands
        if off in (60, 120, 180) and abs(dist) >= 10 and px_lead is not None \
                and 0.10 <= px_lead <= 0.85:
            band = min(int((px_lead - 0.5) / 0.1), 3) if px_lead >= 0.5 else -1
            add(f"A T+{off} band{band}", up_lead, win_up, win_pay, px_lead)
            # D: imbalance at T+60
            if off == 60:
                bd = sum(sz for _, sz in (bids or [])[:5])
                ad = sum(sz for _, sz in (asks or [])[:5])
                if bd + ad > 0:
                    imb = (bd - ad) / (bd + ad)
                    aligned = (imb > 0) == up_lead
                    add(f"D imb {'aligned' if aligned else 'against'}",
                        up_lead, win_up, win_pay, px_lead)
                    if abs(imb) >= 0.5:
                        add(f"D |imb|>=0.5 {'aligned' if aligned else 'against'}",
                            up_lead, win_up, win_pay, px_lead)
            # E: collect E1 trades with sigma
            if off == 60 and sig:
                e1_vol.append((sig, up_lead, win_up, win_pay, px_lead))
        # B: fair-gap
        if off in (60, 120, 180) and sig:
            fair_up = Phi(dist / (sig * spot_now * math.sqrt(tau)))
            for up, px in ((True, buy_vwap(asks)), (False, buy_vwap(
                    [[1-p, sz] for p, sz in (bids or [])]))):
                if px is None or not (0.10 <= px <= 0.85): continue
                fair = fair_up if up else 1 - fair_up
                for g in (0.03, 0.05):
                    if fair - px >= g:
                        add(f"B T+{off} gap>={g}", up, win_up, win_pay, px)
        # C: near-strike tail
        if off in (240, 270):
            for lim in (10, 15):
                if abs(dist) < lim:
                    if px_lag is not None and 0.10 <= px_lag <= 0.85:
                        add(f"C T-{300-off} |d|<{lim} lagging",
                            not up_lead, win_up, win_pay, px_lag)
                    if px_lead is not None and 0.10 <= px_lead <= 0.85:
                        add(f"C T-{300-off} |d|<{lim} leading",
                            up_lead, win_up, win_pay, px_lead)

# E terciles
e1_vol.sort()
n3 = len(e1_vol) // 3
for i, name in enumerate(("low", "mid", "high")):
    for sig, up, win_up, win_pay, avg in e1_vol[i*n3:(i+1)*n3 if i < 2 else None]:
        add(f"E E1 vol-{name}", up, win_up, win_pay, avg)

print(f"completed BTC windows: {n_windows}")
print(f"{'config':<28} {'n':>5} {'win%':>6} {'avgPx':>7} {'win-ask':>8} {'z':>6} {'PnL':>9}")
for key in sorted(stats):
    n, wins, px, pnl = stats[key]
    if n == 0: continue
    wr, av = wins / n, px / n; wa = wr - av
    se = math.sqrt(wr * (1 - wr) / n)
    print(f"{key:<28} {n:>5} {wr:>6.3f} {av:>7.4f} {wa:>+8.4f} {wa/se:>+6.2f} {pnl:>+9.2f}")
print("DONE")
