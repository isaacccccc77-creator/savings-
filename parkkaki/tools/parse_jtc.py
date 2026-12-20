#!/usr/bin/env python3
"""Turn JTC's "carpark details" PDF (Jan 2025) into structured data for ParkKaki.

For every carpark it keeps:
  * the exact text JTC published (car / motorcycle / heavy vehicle / season / operator), shown as-is in the app
  * a machine-readable CAR rate profile, used by the in-app cost estimator
  * map coordinates, looked up from Overture (OpenStreetMap) address points using jtc_geocode_hints.json

Usage:  python3 parse_jtc.py <jtc_carpark-details.pdf> <sg_addresses.parquet> <out.json>
"""
import json, pathlib, re, sys, statistics

import pdfplumber

HERE = pathlib.Path(__file__).parent

DAY_HEADERS = {
    'monday to saturday': [1, 2, 3, 4, 5, 6],
    'sunday & public holidays': [7, 8],
    'sunday & public holiday': [7, 8],
    'monday to sunday/public holiday': [1, 2, 3, 4, 5, 6, 7, 8],
    'monday to sunday/public holidays': [1, 2, 3, 4, 5, 6, 7, 8],
    'monday to sunday/public holidays (normal)': [1, 2, 3, 4, 5, 6, 7, 8],
    'monday to sunday': [1, 2, 3, 4, 5, 6, 7, 8],
    'monday to friday': [1, 2, 3, 4, 5],
    'monday to friday (promotional)': [1, 2, 3, 4, 5],
    'saturday': [6],
    'saturday, sunday & ph': [6, 7, 8],
    'saturday to sunday/public holidays': [6, 7, 8],
    'saturday to sunday & public holidays (promotional)': [6, 7, 8],
    'friday to sunday': [5, 6, 7],
}
VEHICLES = ('Car', 'Motorcycle', 'Heavy Vehicle', 'Container', 'Containers (excluding Prime Mover)')


def hhmm(s):
    return int(s[:2]) * 60 + int(s[2:])


def money(s):
    """'60cents' -> 0.6, '$1.20' -> 1.2"""
    s = s.strip()
    m = re.match(r'\$?\s*([\d.]+)\s*(cents?)?', s)
    v = float(m.group(1))
    return round(v / 100, 2) if m.group(2) else v


def parse_rate(text):
    """Parse the part after 'HHMM to HHMM - ' into a segment dict (without from/to)."""
    t = text.strip()
    low = t.lower()
    if 'free parking' in low:
        return {'k': 'f'}
    if 'reserved parking only' in low or 'not applicable' in low:
        return {'k': 'x'}
    cap = re.search(r'capped (?:at )?(\$[\d.]+)', t)
    seg = {}
    m = re.search(r'(\$?[\d.]+\s*cents?|\$[\d.]+)\s*(?:/|per)\s*(?:per )?entry', t, re.I)
    if m:
        seg = {'k': 'e', 'p': money(m.group(1))}
    else:
        m = re.search(r'(\$?[\d.]+\s*cents?|\$[\d.]+)\s*(?:/|per)\s*(\d+)\s*mins', t, re.I)
        if not m:
            raise ValueError(f'unparsed rate: {text!r}')
        seg = {'k': 'r', 'p': money(m.group(1)), 'u': int(m.group(2))}
        if 'per min' in low:
            seg['m'] = 1  # charged per minute (pro-rated) rather than per started block
    if cap:
        seg['c'] = money(cap.group(1))
    return seg


def parse_car_profile(cell):
    """Return a profile {'cur':'SGD','kind':'sched','sched':[{'d':[...],'segs':[...]}, ...]} for the Car block."""
    lines = [l.strip() for l in cell.split('\n') if l.strip()]
    car, cur = [], None
    for l in lines:
        if l in VEHICLES or l.startswith('Container'):
            cur = l
            continue
        if cur == 'Car':
            car.append(l)
    if not car:
        return None, 'No car parking listed'
    if len(car) == 1 and car[0].lower().startswith('not applicable'):
        return None, 'No short-term car parking'
    sched, block = [], None
    for l in car:
        key = l.lower().rstrip(':')
        if key in DAY_HEADERS:
            block = {'d': DAY_HEADERS[key], 'segs': []}
            sched.append(block)
            continue
        if block is None:  # rate given with no day header (applies to all days)
            block = {'d': [1, 2, 3, 4, 5, 6, 7, 8], 'segs': []}
            sched.append(block)
        m = re.match(r'^(\d{4}) to (\d{4})\s*-\s*(.*)$', l)
        if m:
            seg = parse_rate(m.group(3))
            seg.update(f=hhmm(m.group(1)), t=hhmm(m.group(2)))
            block['segs'].append(seg)
            continue
        m = re.match(r'^Full day\s*-\s*(.*)$', l, re.I)
        if m:
            seg = parse_rate(m.group(1))
            seg.update(f=0, t=1440)
            block['segs'].append(seg)
            continue
        m = re.match(r'^capped at (\$[\d.]+)$', l, re.I)
        if m and block['segs']:
            block['segs'][-1]['c'] = money(m.group(1))
            continue
        if l.lower().startswith('not applicable'):
            block['segs'].append({'f': 0, 't': 1440, 'k': 'x'})
            continue
        if l.lower().startswith('first session'):
            continue
        raise ValueError(f'unparsed car line: {l!r}')
    # A lunchtime free window (e.g. 1200-1330) inside a charged window: keep both; the free one is listed
    # after the charged one, and the estimator gives later segments priority when they overlap.
    return {'cur': 'SGD', 'kind': 'sched', 'sched': sched}, None


def split_blocks(cell):
    """Split the hourly-rate cell into {'Car': text, 'Motorcycle': text, ...} for display."""
    out, cur = {}, None
    for l in cell.split('\n'):
        l = l.strip()
        if not l:
            continue
        if l in VEHICLES or l.startswith('Container'):
            cur = 'Container' if l.startswith('Container') else l
            out[cur] = []
            continue
        out.setdefault(cur or 'Note', []).append(l)
    return {k: '\n'.join(v) for k, v in out.items()}


class Geocoder:
    def __init__(self, addresses_parquet):
        import pyarrow.parquet as pq
        from shapely import wkb
        self.by_num, self.by_street = {}, {}
        for r in pq.read_table(addresses_parquet, columns=['number', 'street', 'geometry']).to_pylist():
            if not r['street']:
                continue
            g = wkb.loads(r['geometry'])
            st = r['street'].upper().strip()
            self.by_street.setdefault(st, []).append((g.y, g.x))
            if r['number']:
                self.by_num.setdefault((r['number'].upper().strip(), st), (g.y, g.x))

    def lookup(self, q):
        if '|' in q:
            num, st = q.split('|')
            hit = self.by_num.get((num.upper(), st.upper()))
            return (hit, 'block') if hit else (None, None)
        pts = self.by_street.get(q.upper())
        if not pts:
            return None, None
        # median is robust to the odd mis-geocoded address on long streets
        return (statistics.median(p[0] for p in pts), statistics.median(p[1] for p in pts)), 'street'


def main(pdf_path, addr_path, out_path):
    hints = json.loads((HERE / 'jtc_geocode_hints.json').read_text())
    geo = Geocoder(addr_path)
    rows = []
    with pdfplumber.open(pdf_path) as pdf:
        for page_no, page in enumerate(pdf.pages, 1):
            for table in page.extract_tables():
                for r in table:
                    cells = [(c or '').strip() for c in r]
                    if not any(cells) or cells[0].startswith('Carpark Name'):
                        continue
                    rows.append((page_no, cells))
    out, seen, problems = [], {}, []
    for page_no, cells in rows:
        name = re.sub(r'\s+', ' ', cells[0])
        public = len(cells) == 4
        hourly = cells[1]
        season = cells[2] if public else ''
        operator = re.sub(r'\s+', ' ', cells[-1])
        profile, why = parse_car_profile(hourly)
        h = hints.get(name)
        if h is None:
            problems.append(f'no geocode hint for {name!r}')
            continue
        ll, prec = None, None
        for q in h.get('q', []):
            ll, prec = geo.lookup(q)
            if ll:
                break
        if not ll and h.get('ll'):
            ll, prec = tuple(h['ll']), 'manual'
        if not ll:
            problems.append(f'could not geocode {name!r}')
            continue
        seen[name] = seen.get(name, 0) + 1
        cid = 'jtc-' + re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-') + (f'-{seen[name]}' if seen[name] > 1 else '')
        out.append({
            'id': cid,
            'name': f'JTC {name}' if not name.upper().startswith('JTC') else name,
            'lat': round(ll[0], 6), 'lon': round(ll[1], 6),
            'loc_precision': prec,
            'kind': 'JTC public carpark' if public else 'JTC private carpark',
            'operator': operator,
            'rates_text': split_blocks(hourly),
            'season_text': season,
            'profile': profile,
            'profile_note': why,
            'source_page': page_no,
        })
    pathlib.Path(out_path).write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(f'{len(out)} JTC carparks -> {out_path}')
    from collections import Counter
    print('location precision:', Counter(o['loc_precision'] for o in out))
    for p in problems:
        print('WARN', p)


if __name__ == '__main__':
    main(*sys.argv[1:4])
