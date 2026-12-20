#!/usr/bin/env python3
"""Combine every source into parkkaki/data/carparks.js (loaded by the app as window.PK_DATA).

Sources (see ../README.md, "Rebuilding the data", for where each comes from):
  .cache/infra_parking.parquet, places_parking.parquet, divisions.parquet  <- fetch_overture.py
  .cache/jtc.json                                                          <- parse_jtc.py
  .cache/hdb_carparks.json   (optional)                                    <- fetch_sg_gov.py
  .cache/lta_rates.json      (optional)                                    <- fetch_sg_gov.py
  .cache/lta_geo.json        (optional)                                    <- geocode_lta.py
  curated.json                                                             <- hand-checked mall/area rates

Usage: python3 build_data.py
"""
import datetime, json, math, pathlib, re
from collections import Counter

import pyarrow.parquet as pq
from shapely import wkb
from shapely.ops import unary_union
from shapely.prepared import prep
from shapely.strtree import STRtree
from shapely.geometry import Point

HERE = pathlib.Path(__file__).parent
CACHE = HERE / '.cache'
OUT = HERE.parent / 'data' / 'carparks.js'

# ---------------------------------------------------------------- helpers

def dist_m(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    x = (lo2 - lo1) * math.cos((la1 + la2) / 2)
    return 6371000 * math.hypot(x, la2 - la1)


class Near:
    """Tiny grid index for 'is there already a carpark within N metres?' checks."""
    def __init__(self, cell=0.002):
        self.cell, self.grid = cell, {}

    def add(self, lat, lon, tag=None):
        k = (int(lat / self.cell), int(lon / self.cell))
        self.grid.setdefault(k, []).append((lat, lon, tag))

    def any_within(self, lat, lon, metres):
        ci, cj = int(lat / self.cell), int(lon / self.cell)
        r = int(metres / 111000 / self.cell) + 1
        for i in range(ci - r, ci + r + 1):
            for j in range(cj - r, cj + r + 1):
                for p in self.grid.get((i, j), ()):
                    if dist_m((lat, lon), p) <= metres:
                        return p
        return None


def clean_name(n):
    n = (n or '').strip()
    return '' if n.lower() in ('parking', 'car park', 'carpark', 'parkir', 'tempat letak kereta', 'p', 'parking lot') else n


# ---------------------------------------------------------------- regions

div = pq.read_table(CACHE / 'divisions.parquet').to_pylist()
country_poly = {}
region_polys = []
REGION_ALIAS = {'Pulau Pinang': 'Penang', 'Wilayah Persekutuan Kuala Lumpur': 'Kuala Lumpur',
                'Wilayah Persekutuan Putrajaya': 'Putrajaya', 'Wilayah Persekutuan Labuan': 'Labuan'}
for d in div:
    g = wkb.loads(d['geometry'])
    if d['subtype'] == 'country':
        country_poly.setdefault(d['country'], []).append(g)
    elif d['country'] == 'MY' and d['class'] == 'land':
        name = (d['names'] or {}).get('primary')
        region_polys.append((REGION_ALIAS.get(name, name), g))
country_prep = {k: prep(unary_union(v)) for k, v in country_poly.items()}
REGIONS = ['Singapore'] + sorted({n for n, _ in region_polys})
region_tree = STRtree([g for _, g in region_polys])


def locate(lat, lon):
    p = Point(lon, lat)
    for cc in ('SG', 'MY'):
        if country_prep[cc].contains(p):
            break
    else:
        return None, None
    if cc == 'SG':
        return 'SG', 0
    for i in region_tree.query(p):
        if region_polys[i][1].contains(p):
            return 'MY', REGIONS.index(region_polys[i][0])
    # on the coast / just outside a state outline: nearest state
    i = region_tree.nearest(p)
    return 'MY', REGIONS.index(region_polys[i][0])


# ---------------------------------------------------------------- rate profiles

profiles = {}


def hdb_profile(central, night, free_from, electronic, short_term):
    """HDB short-term parking (see curated.json area_guides.Singapore for the sources).

    free_from: minute of the day free parking starts on Sundays & public holidays (420 = 7am,
    780 = 1pm, ends 10.30pm either way), or None when the car park has no free parking."""
    key = 'hdb_{}_n{}_f{}_e{}_{}'.format('C' if central else 'N', int(night), free_from or 0, int(electronic),
                                    re.sub(r'[^A-Z0-9]', '', short_term.upper()))
    if key in profiles:
        return key
    m = {'m': 1} if electronic else {}
    day_cap = 20 if central else 12

    def rate(f, t, p, **kw):
        return dict(k='r', p=p, u=30, f=f, t=t, **m, **kw)

    if central:
        wk_day = [rate(420, 1020, 1.2, cg='day', c=day_cap), rate(1020, 1350, 0.6, cg='day', c=day_cap)]
        sun_day = [rate(420, 1350, 0.6, cg='day', c=day_cap)]
    else:
        wk_day = [rate(420, 1350, 0.6, c=day_cap)]
        sun_day = [rate(420, 1350, 0.6, c=day_cap)]
    night_seg = [rate(1350, 420, 0.6, c=5)] if night else [rate(1350, 420, 0.6)]
    if free_from is not None:
        sun_day = ([rate(420, free_from, 0.6, c=day_cap)] if free_from > 420 else []) + [{'k': 'f', 'f': free_from, 't': 1350}]
    sched = [{'d': [1, 2, 3, 4, 5, 6], 'segs': wk_day + night_seg},
             {'d': [7, 8], 'segs': sun_day + night_seg}]
    st = short_term.upper().replace(' ', '')
    if st == 'NO':
        sched = [{'d': [1, 2, 3, 4, 5, 6, 7, 8], 'segs': [{'k': 'x', 'f': 0, 't': 1440}]}]
    elif st not in ('WHOLEDAY', ''):
        mm = re.match(r'(\d+)(?:\.(\d+))?(AM|PM)-(\d+)(?:\.(\d+))?(AM|PM)', st)
        if mm:
            def mins(h, mi, ap):
                h = int(h) % 12 + (12 if ap == 'PM' else 0)
                return h * 60 + int(mi or 0)
            f, t = mins(*mm.group(1, 2, 3)), mins(*mm.group(4, 5, 6))
            for s in sched:  # outside the allowed window: no short-term parking (listed after, so it wins)
                s['segs'].append({'k': 'x', 'f': t, 't': f})
    pf = {'cur': 'SGD', 'kind': 'sched', 'sched': sched}
    if night:
        # Night Parking Scheme car parks: whole day (7am to 7am next day) capped at the day cap too.
        # Without the scheme the whole-day window is only 7am-10.30pm (already the day segment's cap).
        pf['cycle'] = {'s': 420, 'c': day_cap}
    if electronic:
        pf['grace'] = 15  # no charge if you exit within 15 minutes of entry
    profiles[key] = pf
    return key


# ---------------------------------------------------------------- collect

rich = []      # carparks with details (HDB, JTC, curated, LTA)
near = Near()      # detailed carparks only
near_all = Near()  # everything added so far (OSM duplicates of one car park are often several touching polygons)

# 1. curated malls / airports / buildings
cur = json.loads((HERE / 'curated.json').read_text())
for p in cur['places']:
    cc, reg = locate(p['lat'], p['lon'])
    item = {'id': p['id'], 'n': p['name'], 'la': p['lat'], 'lo': p['lon'], 'c': p['c'], 'r': reg if reg is not None else 0,
            'src': 'mall', 'k': p['kind'], 'rates': p['rates'], 'srcs': p['sources']}
    for k in ('flag', 'note'):
        if p.get(k):
            item[k] = p[k]
    if p.get('profile'):
        key = 'cur_' + p['id']
        profiles[key] = p['profile']
        item['pf'] = key
    rich.append(item)
    near.add(p['lat'], p['lon'], 'mall')

# 2. JTC (from the PDF)
jtc_path = CACHE / 'jtc.json'
for j in json.loads(jtc_path.read_text()):
    item = {'id': j['id'], 'n': j['name'], 'la': j['lat'], 'lo': j['lon'], 'c': 'SG', 'r': 0, 'src': 'jtc',
            'k': j['kind'], 'op': j['operator'], 'rt': j['rates_text'], 'pg': j['source_page'], 'lp': j['loc_precision']}
    if j['season_text']:
        item['season'] = j['season_text']
    if j['profile']:
        key = 'jtc_' + j['id']
        profiles[key] = j['profile']
        item['pf'] = key
    elif j['profile_note']:
        item['note'] = j['profile_note']
    rich.append(item)
    near.add(j['lat'], j['lon'], 'jtc')

# 3. HDB car parks (data.gov.sg), optional
hdb_path = CACHE / 'hdb_carparks.json'
CENTRAL = {'ACB', 'BBB', 'BRB1', 'CY', 'DUXM', 'HLM', 'KAB', 'KAM', 'KAS', 'PRM', 'SLS', 'SR1', 'SR2', 'TPM', 'UCS', 'WCB'}
n_hdb = 0
if hdb_path.exists():
    from pyproj import Transformer
    svy = Transformer.from_crs('EPSG:3414', 'EPSG:4326', always_xy=True)
    for h in json.loads(hdb_path.read_text()):
        lon, lat = svy.transform(float(h['x_coord']), float(h['y_coord']))
        code = h['car_park_no'].strip()
        free = h['free_parking'].strip().upper()
        item = {'id': 'hdb-' + code, 'n': h['address'].title(), 'la': round(lat, 6), 'lo': round(lon, 6),
                'c': 'SG', 'r': 0, 'src': 'hdb', 'code': code,
                'k': h['car_park_type'].title(), 'sys': h['type_of_parking_system'].title(),
                'st': h['short_term_parking'].title(), 'fp': free.title(), 'np': h['night_parking'].strip().upper() == 'YES',
                'dk': int(float(h['car_park_decks'] or 0)), 'gh': float(h['gantry_height'] or 0),
                'bs': h['car_park_basement'].strip().upper() == 'Y'}
        if code in CENTRAL:
            item['ca'] = 1
        fm = re.search(r'FR (\d+)(?:\.(\d+))?(AM|PM)', free)
        free_from = None
        if fm:
            free_from = (int(fm.group(1)) % 12 + (12 if fm.group(3) == 'PM' else 0)) * 60 + int(fm.group(2) or 0)
        item['pf'] = hdb_profile(code in CENTRAL, item['np'], free_from,
                                 'ELECTRONIC' in h['type_of_parking_system'].upper(), h['short_term_parking'])
        rich.append(item)
        near.add(item['la'], item['lo'], 'hdb')
        n_hdb += 1

# 4. LTA OneMotoring car park rates (data.gov.sg), optional. Free text only, so no calculator profile.
#    Pins come from geocode_lta.py. Where a curated/JTC car park already sits at the same place
#    (same building, shared name word), the LTA rates are attached to it instead of adding a pin.
n_lta = n_lta_attached = n_lta_nopin = 0
lta_path, lta_geo_path = CACHE / 'lta_rates.json', CACHE / 'lta_geo.json'
STOP = {'the', 'hotel', 'singapore', 'car', 'park', 'carpark', 'centre', 'center', 'building', 'tower', 'mall',
        'shopping', 'plaza', 'and', 'of', 'at', 'off', 'street', 'road', 'jtc', 'jewel', 'terminal'}


def words(n):
    return {w for w in re.findall(r'[a-z0-9]+', n.lower()) if len(w) > 1 and w not in STOP}


if lta_path.exists() and lta_geo_path.exists():
    geo = json.loads(lta_geo_path.read_text())
    groups = {}
    for r in json.loads(lta_path.read_text()):
        g = groups.setdefault(r['carpark'].strip(), {'cats': [], 'rows': []})
        if r['category'] not in g['cats']:
            g['cats'].append(r['category'])
        row = {'w1': r['weekdays_rate_1'], 'w2': r['weekdays_rate_2'], 'sa': r['saturday_rate'],
               'su': r['sunday_publicholiday_rate']}
        row = {k: re.sub(r'\s+', ' ', v or '').strip() for k, v in row.items()}
        row = {k: v for k, v in row.items() if v and v != '-'}
        if row and row not in g['rows']:
            g['rows'].append(row)
    targets = [it for it in rich if it['c'] == 'SG' and it['src'] in ('mall', 'jtc')]
    for name, g in groups.items():
        pos = geo.get(name)
        if not pos:
            n_lta_nopin += 1
            continue
        lta_rec = {'n': name, 'rows': g['rows']}
        hit = None
        for it in targets:
            if dist_m((pos['lat'], pos['lon']), (it['la'], it['lo'])) < 200 and words(name) & words(it['n']):
                hit = it
                break
        if hit:
            hit.setdefault('lta', []).append(lta_rec)
            n_lta_attached += 1
            continue
        cat = next((c for c in g['cats'] if c != 'Hotels'), g['cats'][0])
        kind = 'Hotel car park' if 'Hotels' in g['cats'] else ('Attraction car park' if cat == 'Singapore Attractions' else 'Building car park')
        slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:40]
        item = {'id': 'lta-' + slug, 'n': name, 'la': round(pos['lat'], 6), 'lo': round(pos['lon'], 6), 'c': 'SG', 'r': 0,
                'src': 'mall', 'k': kind, 'area': cat, 'lta': [lta_rec]}
        how = pos.get('how')
        if how == 'street':
            item['lp'] = 'street'
        elif how == 'manual' or (how == 'places' and pos.get('n', 0) < 3):
            item['lp'] = 'manual'
        rich.append(item)
        near.add(item['la'], item['lo'], 'lta')
        n_lta += 1

# 5. OpenStreetMap car parks (via Overture)
EXCLUDE_ACCESS = {'private', 'no', 'permit', 'employees', 'delivery', 'university', 'designated', 'licence'}
TYPE_CODE = {'surface': 's', 'multi-storey': 'm', 'underground': 'u', 'street_side': 't', 'lane': 't', 'layby': 't',
             'shoulder': 't', 'rooftop': 'r', 'carports': 'c', 'sheds': 'c', 'garage_boxes': 'g', 'garage': 'g'}
osm = []
names = []
name_idx = {}
stats = Counter()


def nid(n):
    if not n:
        return -1
    if n not in name_idx:
        name_idx[n] = len(names)
        names.append(n)
    return name_idx[n]


for r in pq.read_table(CACHE / 'infra_parking.parquet').to_pylist():
    tags = dict(r['source_tags'] or {})
    if tags.get('access') in EXCLUDE_ACCESS:
        stats['skip_private'] += 1
        continue
    g = wkb.loads(r['geometry'])
    pt = g if g.geom_type == 'Point' else g.representative_point()
    lat, lon = round(pt.y, 6), round(pt.x, 6)
    cc, reg = locate(lat, lon)
    if not cc:
        stats['skip_outside'] += 1
        continue
    name = clean_name((r['names'] or {}).get('primary'))
    # skip if a detailed carpark (HDB/JTC/mall) already sits here
    if near.any_within(lat, lon, 45 if cc == 'SG' else 30):
        stats['skip_dup_rich'] += 1
        continue
    if near_all.any_within(lat, lon, 20):
        stats['skip_dup_osm'] += 1
        continue
    fee = tags.get('fee', '').lower()
    fee_c = 'y' if fee in ('yes',) or re.search(r'[1-9]', fee) else ('n' if fee in ('no', 'rm0.00', '$0.00') else '')
    flags = TYPE_CODE.get(tags.get('parking', ''), '')
    if r['class'] == 'motorcycle_parking':
        flags += 'M'
    if tags.get('access') == 'customers':
        flags += 'C'
    if tags.get('park_ride') in ('yes', 'bus', 'train'):
        flags += 'P'
    if tags.get('covered') == 'yes':
        flags += 'v'
    cap = tags.get('capacity', '')
    cap = int(cap) if cap.isdigit() and 0 < int(cap) < 20000 else 0
    op = tags.get('operator', '')
    rec = [lat, lon, nid(name), flags + ('|' + fee_c if fee_c else ''), reg, cap, nid(op), 0 if cc == 'SG' else 1]
    if fee and fee not in ('yes', 'no'):
        rec.append(fee[:60])
    osm.append(rec)
    near_all.add(lat, lon, 'osm')
    stats['osm_' + cc] += 1

# 6. Extra parking POIs from Overture places (Meta/Microsoft-sourced), only where nothing else is close
for r in pq.read_table(CACHE / 'places_parking.parquet').to_pylist():
    if (r['confidence'] or 0) < 0.6:
        continue
    g = wkb.loads(r['geometry'])
    lat, lon = round(g.y, 6), round(g.x, 6)
    cc, reg = locate(lat, lon)
    if not cc:
        continue
    if near.any_within(lat, lon, 80) or near_all.any_within(lat, lon, 80):
        stats['skip_dup_place'] += 1
        continue
    name = clean_name((r['names'] or {}).get('primary'))
    osm.append([lat, lon, nid(name), 'X', reg, 0, -1, 0 if cc == 'SG' else 1])
    near_all.add(lat, lon, 'place')
    stats['place_' + cc] += 1

release = (CACHE / 'RELEASE').read_text().strip() if (CACHE / 'RELEASE').exists() else '?'
data = {
    'built': datetime.date.today().isoformat(),
    'overture': release,
    'regions': REGIONS,
    'profiles': profiles,
    'rich': rich,
    'osmNames': names,
    'osm': osm,
    'ltaCount': n_lta + n_lta_attached,
    'guides': cur['area_guides'],
    'curatedChecked': cur['checked'],
}
OUT.parent.mkdir(exist_ok=True)
js = 'window.PK_DATA=' + json.dumps(data, ensure_ascii=False, separators=(',', ':')) + ';\n'
OUT.write_text(js)
print(f'wrote {OUT} ({len(js) / 1e6:.2f} MB)')
print(f'rich={len(rich)} (hdb={n_hdb}, lta pins={n_lta}, lta attached={n_lta_attached}, lta no pin={n_lta_nopin}) '
      f'osm+places={len(osm)} profiles={len(profiles)}')
print(dict(stats))
