#!/usr/bin/env python3
"""Debug: what do recorder clob Up/Down rows actually contain?"""
import json, gzip, collections

BASE = '/root/polymarket-recorder/data'
rows = []
with gzip.open(f'{BASE}/clob-2026-11-25.jsonl.gz', 'rt') as fh:
    for l in fh:
        r = json.loads(l)
        rows.append(r)
print('total rows:', len(rows))
print('sample row:', json.dumps(rows[100])[:400])
print('outcome values:', collections.Counter(r.get('outcome') for r in rows[:200000]))

# pair Up/Down rows by (slug, _recv rounded to 0.1s) and compare quotes
by = {}
for r in rows[:400000]:
    key = (r['slug'], round(r['_recv'], 0))
    by.setdefault(key, {})[r.get('outcome')] = r
n_pair = 0
sums = []
mirror_hits = 0
copy_hits = 0
for key, d in by.items():
    if 'Up' in d and 'Down' in d:
        u, dn = d['Up'], d['Down']
        if u.get('ask') is not None and dn.get('ask') is not None:
            n_pair += 1
            sums.append(u['ask'] + dn['ask'])
            if abs(dn['ask'] - (1 - u['bid'])) < 0.011 if u.get('bid') is not None else False:
                mirror_hits += 1
            if abs(dn['ask'] - u['ask']) < 0.001:
                copy_hits += 1
        if n_pair <= 5:
            print(key, 'UP bid/ask:', u.get('bid'), u.get('ask'), '| DOWN bid/ask:', dn.get('bid'), dn.get('ask'),
                  '| UP asset:', str(u.get('asset'))[:12], 'DOWN asset:', str(dn.get('asset'))[:12])
print('pairs checked:', n_pair)
if sums:
    import statistics
    print('up_ask+down_ask: mean', round(statistics.mean(sums), 4), 'min', min(sums), 'max', max(sums))
print('down_ask == 1-up_bid (mirror):', mirror_hits, '| down_ask == up_ask (copy):', copy_hits)
