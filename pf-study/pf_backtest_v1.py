#!/usr/bin/env python3
"""PredictFun 5m tail/reversal strategy test v1 (frozen design).

Prices: REAL recorded Polymarket CLOB best asks (Azure recorder, 2026-11-25..28).
Settlement: PredictFun's rule -- Chainlink point-to-point, proxied by Binance spot
  open (w+2s) vs close (w+298s). Winner = official-style point comparison.
Fees: PredictFun taker formula, fee/share = 2% * min(p, 1-p), added to cost.
Stake: $5 per trade. One trade per window per rule max.
"""
import json, glob, gzip, bisect, sys

DAYS = ['2026-11-25', '2026-11-26', '2026-11-27', '2026-11-28']
BASE = '/root/polymarket-recorder/data'

# ---- load spot prints ----
prints = []
for d in DAYS:
    for pat in (f'{BASE}/binance-{d}.jsonl.gz', f'{BASE}/binance-{d}.jsonl'):
        try:
            op = gzip.open(pat, 'rt') if pat.endswith('.gz') else open(pat)
            with op as fh:
                for l in fh:
                    r = json.loads(l)
                    prints.append((r['ts'], r['p']))
            break
        except FileNotFoundError:
            continue
prints.sort()
ts = [p[0] for p in prints]; px = [p[1] for p in prints]
print(f'spot prints: {len(prints)}', flush=True)

def price_at(t):
    i = bisect.bisect_right(ts, t) - 1
    return px[i] if i >= 0 else None

# ---- collect book snapshots at decision times ----
# decisions: for window start w: T-60 at w+240, T-30 at w+270
# snap[(w, tau, outcome)] = (recv, ask)
targets = {}  # w -> {tau: t}
start = int(prints[0][0] // 300 * 300) + 300
end = int(prints[-1][0] // 300 * 300) - 300
w = start
while w < end:
    targets[w] = (w + 240, w + 270)
    w += 300
snap = {}
for d in DAYS:
    for pat in (f'{BASE}/clob-{d}.jsonl.gz', f'{BASE}/clob-{d}.jsonl'):
        try:
            op = gzip.open(pat, 'rt') if pat.endswith('.gz') else open(pat)
            with op as fh:
                for l in fh:
                    r = json.loads(l)
                    slug = r.get('slug', '')
                    if not slug.startswith('btc-updown-5m-'):
                        continue
                    try:
                        ws = int(slug.rsplit('-', 1)[1])
                    except ValueError:
                        continue
                    if ws not in targets:
                        continue
                    recv = r['_recv']; ask = r.get('ask')
                    if ask is None:
                        continue
                    oc = r.get('outcome')
                    for tau, tdec in ((60, targets[ws][0]), (30, targets[ws][1])):
                        if tdec - 6 <= recv <= tdec:
                            key = (ws, tau, oc)
                            if key not in snap or recv > snap[key][0]:
                                snap[key] = (recv, ask)
            break
        except FileNotFoundError:
            continue
    print(f'clob day {d} done, snaps={len(snap)}', flush=True)

# ---- evaluate frozen rules ----
def pf_fee(p):
    return 0.02 * min(p, 1 - p)

RULES = {
    'R1_rev_T60_dist<25_ask<=0.20': (60, lambda dist, side_is_leader: (not side_is_leader) and abs(dist) < 25, 0.20),
    'R2_rev_T30_dist<25_ask<=0.15': (30, lambda dist, side_is_leader: (not side_is_leader) and abs(dist) < 25, 0.15),
    'R3_tail_T30_dist>=50_ask<=0.98': (30, lambda dist, side_is_leader: side_is_leader and abs(dist) >= 50, 0.98),
    'R4_cheap_T30_ask<=0.10_anydist': (30, lambda dist, side_is_leader: (not side_is_leader), 0.10),
}
res = {k: {'n': 0, 'wins': 0, 'pnl': 0.0, 'ask_sum': 0.0} for k in RULES}
nwin = 0
for ws, (t60, t30) in targets.items():
    strike = price_at(ws + 2)
    final = price_at(ws + 298)
    if not strike or not final:
        continue
    nwin += 1
    win_up = final > strike
    for name, (tau, cond, ask_cap) in RULES.items():
        dist = price_at(ws + 300 - tau) - strike if price_at(ws + 300 - tau) else None
        if dist is None or dist == 0:
            continue
        leader_up = dist > 0
        for side_up in (True, False):
            is_leader = (side_up == leader_up)
            if not cond(dist, is_leader):
                continue
            got = snap.get((ws, tau, 'Up' if side_up else 'Down'))
            if not got:
                continue
            ask = got[1]
            if not (0 < ask <= ask_cap):
                continue
            cost_share = ask + pf_fee(ask)
            shares = 5.0 / cost_share
            won = (side_up == win_up)
            pnl = shares * (1.0 if won else 0.0) - 5.0
            r = res[name]
            r['n'] += 1; r['wins'] += won; r['pnl'] += pnl; r['ask_sum'] += ask
            break  # one side per rule per window
print(f'windows settled (PF rule): {nwin}')
for name, r in res.items():
    if r['n']:
        print(f"{name}: n={r['n']} win%={100*r['wins']/r['n']:.1f} avg_ask={r['ask_sum']/r['n']:.3f} PnL=${r['pnl']:+.2f} per_trade=${r['pnl']/r['n']:+.2f}")
    else:
        print(f'{name}: n=0')
print('DONE')
