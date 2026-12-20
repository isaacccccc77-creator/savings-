#!/usr/bin/env python3
"""Place LTA OneMotoring car parks (names only, e.g. "ION Orchard", "Hindoo Road Off-Street") on the map.

Evidence used, strongest first:
  1. lta_geocode_overrides.json  - hand-set [lat, lon] for names the automatic matching gets wrong
  2. house number + street        - Overture/OpenStreetMap address points ("25 Toa Payoh Lorong 8")
  3. "<Road> Off-Street"         - centre of that street's address points (URA off-street car parks)
  4. place names                  - Overture places called exactly that, or whose address mentions it
                                    (shops list their mall). The densest cluster of these points wins,
                                    so one mis-placed POI can't drag the pin across town.
Writes .cache/lta_geo.json: {name: {lat, lon, how, n}}
"""
import json, math, pathlib, re, statistics, sys
from collections import defaultdict

import pyarrow.parquet as pq
from shapely import wkb

HERE = pathlib.Path(__file__).parent
CACHE = HERE / '.cache'


def norm(s):
    s = s.lower().replace('&', ' and ').replace('@', ' ')
    s = re.sub(r"[’'`]", '', s)
    s = re.sub(r'[^a-z0-9]+', ' ', s)
    return ' '.join(s.split())


def dist(a, b):
    x = (b[1] - a[1]) * math.cos(math.radians(a[0]))
    return 111320 * math.hypot(x, b[0] - a[0])


def densest(points, radius=250):
    best = None
    for p in points:
        nb = [q for q in points if dist(p, q) <= radius]
        if best is None or len(nb) > len(best):
            best = nb
    return (statistics.median(q[0] for q in best), statistics.median(q[1] for q in best)), len(best)


def main():
    lta = json.loads((CACHE / 'lta_rates.json').read_text())
    overrides = json.loads((HERE / 'lta_geocode_overrides.json').read_text())
    # addresses
    by_num, by_street = {}, defaultdict(list)
    for r in pq.read_table(CACHE / 'sg_addresses.parquet', columns=['number', 'street', 'geometry']).to_pylist():
        if not r['street']:
            continue
        g = wkb.loads(r['geometry'])
        st = norm(r['street'])
        by_street[st].append((g.y, g.x))
        if r['number']:
            by_num.setdefault((r['number'].lower(), st), (g.y, g.x))
    # places
    exact, addr_tokens = defaultdict(list), []
    for r in pq.read_table(CACHE / 'sg_places.parquet', columns=['names', 'geometry', 'confidence', 'addresses']).to_pylist():
        n = (r['names'] or {}).get('primary')
        if not n:
            continue
        g = wkb.loads(r['geometry'])
        pt = (g.y, g.x)
        exact[norm(n)].append((pt, r['confidence'] or 0))
        ad = ((r['addresses'] or [{}])[0] or {}).get('freeform') or ''
        addr_tokens.append((' ' + norm(n + ' ' + ad) + ' ', pt))

    out, misses = {}, []
    for row in lta:
        name = row['carpark']
        if name in out:
            continue
        if name in overrides:
            o = overrides[name]
            if o is None:  # closed, demolished or ambiguous
                out[name] = None
            else:
                out[name] = {'lat': o[0], 'lon': o[1], 'how': 'manual', 'n': 0}
            continue
        base = re.sub(r'\(.*?\)?$', '', name).strip()  # drop "(Formerly …)" etc.
        nb = norm(base)
        # 2. number + street
        m = re.match(r'^(\d+[a-z]?)\s+(.*)$', nb)
        if m:
            hit = by_num.get((m.group(1), m.group(2)))
            if not hit and m.group(2).startswith('toa payoh lorong'):
                hit = by_num.get((m.group(1), 'lorong ' + m.group(2).split()[-1] + ' toa payoh'))
            if hit:
                out[name] = {'lat': hit[0], 'lon': hit[1], 'how': 'address', 'n': 1}
                continue
        # 3. "<street> Off-Street"
        m = re.match(r'^(.*?) off street$', nb)
        if m and by_street.get(m.group(1)):
            pts = by_street[m.group(1)]
            out[name] = {'lat': statistics.median(p[0] for p in pts), 'lon': statistics.median(p[1] for p in pts), 'how': 'street', 'n': len(pts)}
            continue
        # 4. places
        pts = [p for p, c in exact.get(nb, []) if c >= 0.5]
        if len(nb) >= 5:
            key = ' ' + nb + ' '
            pts += [pt for tok, pt in addr_tokens if key in tok]
        if pts:
            (lat, lon), n = densest(pts)
            if n >= 2 or (len(pts) == 1 and nb in exact):
                out[name] = {'lat': lat, 'lon': lon, 'how': 'places', 'n': n}
                continue
        misses.append(name)
    (CACHE / 'lta_geo.json').write_text(json.dumps(out, indent=1))
    print(f'placed {sum(1 for v in out.values() if v)} of {len({r["carpark"] for r in lta})} LTA car parks')
    for m in misses:
        print('MISS', m)
    if '-v' in sys.argv:
        for k, v in sorted(out.items()):
            if not v:
                continue
            print(f"{v['how']:8} n={v['n']:<4} {v['lat']:.5f},{v['lon']:.5f}  {k}")


if __name__ == '__main__':
    main()
