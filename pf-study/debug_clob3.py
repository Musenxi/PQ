#!/usr/bin/env python3
"""Debug 3: trace specific windows end-to-end through the backtest's selection logic."""
import json, glob, gzip, bisect

BASE = '/root/polymarket-recorder/data'
prints = []
with gzip.open(f'{BASE}/binance-2026-11-25.jsonl.gz', 'rt') as fh:
    for l in fh:
        r = json.loads(l)
        prints.append((r['ts'], r['p']))
prints.sort()
ts = [p[0] for p in prints]; px = [p[1] for p in prints]
def price_at(t):
    i = bisect.bisect_right(ts, t) - 1
    return px[i] if i >= 0 else None

# first 6 windows of the day + windows where strike zone dist at T-30 is small
day0 = 1795564800
test_ws = [day0 + 300 * k for k in (2, 3, 4, 5, 6, 7)]
want = {}   # (ws, outcome) -> rows in [ws+255, ws+280]
for ws in test_ws:
    want[ws] = []
with gzip.open(f'{BASE}/clob-2026-11-25.jsonl.gz', 'rt') as fh:
    for l in fh:
        r = json.loads(l)
        slug = r.get('slug', '')
        if not slug.startswith('btc-updown-5m-'):
            continue
        ws = int(slug.rsplit('-', 1)[1])
        if ws in want and ws + 255 <= r['_recv'] <= ws + 280:
            want[ws].append(r)
for ws in test_ws:
    strike = price_at(ws + 2)
    final = price_at(ws + 298)
    p30 = price_at(ws + 270)
    if not strike or not final or not p30:
        print(ws, 'missing spot'); continue
    dist = p30 - strike
    print(f'--- window {ws}: strike={strike:.1f} final={final:.1f} winner={"Up" if final>strike else "Down"} dist@T-30={dist:+.1f}')
    rows = sorted(want[ws], key=lambda r: r['_recv'])
    print(f'    clob rows in [T-45,T-20]: {len(rows)}')
    for r in rows[-4:]:
        print(f"    recv+{r['_recv']-ws:.1f}s {r['outcome']} bid={r.get('bid')} ask={r.get('ask')}")
print('DONE', flush=True)
