import json, glob, bisect

files = sorted(glob.glob('/home/hatch/workspace/pf-study/binance-2026-11-2*.jsonl'))
print('files:', files, flush=True)
prints = []
for f in files:
    with open(f) as fh:
        for l in fh:
            r = json.loads(l)
            prints.append((r['ts'], r['p']))
prints.sort()
print('prints:', len(prints), 'span days:', round((prints[-1][0]-prints[0][0])/86400, 2), flush=True)
ts = [p[0] for p in prints]; px = [p[1] for p in prints]

def price_at(t):
    i = bisect.bisect_right(ts, t) - 1
    return px[i] if i >= 0 else None

taus = [120, 60, 30, 10]
edges = [10, 25, 50, 100, 200]
stats = {tau: {} for tau in taus}
start = int(prints[0][0] // 300 * 300) + 300
end = int(prints[-1][0] // 300 * 300) - 300
w = start; nwin = 0
while w < end:
    strike = price_at(w + 2)
    final = price_at(w + 298)
    if strike and final:
        nwin += 1
        win_up = final > strike
        for tau in taus:
            p_tau = price_at(w + 300 - tau)
            if p_tau is None: continue
            dist = p_tau - strike
            if dist == 0: continue
            flip = ((dist > 0) != win_up)
            ad = abs(dist)
            b = sum(1 for e in edges if ad >= e)
            s = stats[tau].setdefault(b, [0, 0])
            s[0] += 1; s[1] += flip
    w += 300
print('windows used:', nwin)
labels = ['<$10', '$10-25', '$25-50', '$50-100', '$100-200', '>=$200']
for tau in taus:
    print(f'--- tau={tau}s')
    for b in sorted(stats[tau]):
        n, f = stats[tau][b]
        if n >= 15:
            print(f'   {labels[b]}: n={n} flip={100*f/n:.1f}%')
print('DONE')
