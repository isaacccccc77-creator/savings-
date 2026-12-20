#!/usr/bin/env python3
"""Build the ParkKaki comparison page: one self-contained HTML file (dist/parkkaki-compare.html).

Type where you're going (a mall, camp, MRT station, street…), and it ranks the car parks around it
by what your stay would cost and how far you'd walk. Everything is inside the file, including the
place search, so it works offline and inside in-app HTML viewers.

Inputs (run build_data.py first):
  ../data/carparks.js              car parks + rate profiles (HDB, JTC, malls, LTA list, OpenStreetMap)
  .cache/lta_rates.json            LTA rate text, turned into prices by lta_parse.py where possible
  .cache/sg_places.parquet         places to search for (Overture Maps)
  .cache/sg_addresses.parquet      street names (Overture Maps)
  .cache/sg_transit.parquet        MRT/LRT stations, bus interchanges, ferry terminals (OpenStreetMap via Overture)
  .cache/divisions.parquet         Singapore outline
  ../compare/template.html, ../compare/engine.js

Usage: python3 build_compare.py
"""
import collections, datetime, json, pathlib, re, statistics

import pyarrow.parquet as pq
from shapely import wkb
from shapely.ops import unary_union
from shapely.prepared import prep

import lta_parse

HERE = pathlib.Path(__file__).parent
ROOT = HERE.parent
CACHE = HERE / '.cache'
OUT = ROOT / 'dist' / 'parkkaki-compare.html'

js = (ROOT / 'data' / 'carparks.js').read_text()
D = json.loads(js[js.index('=') + 1:js.rstrip().rindex(';')])

# ------------------------------------------------------------------ LTA prices
lta_profiles, lta_ok, lta_bad = {}, 0, 0


def lta_profile(rec):
    """rec = {'n', 'rows'} from the LTA list -> profile key or None."""
    global lta_ok, lta_bad
    if len(rec['rows']) != 1:      # several rate sets under one name: can't tell which applies
        lta_bad += 1
        return None
    try:
        pf = lta_parse.parse_lta(rec['rows'], rec['n'])
    except (ValueError, KeyError, IndexError):
        lta_bad += 1
        return None
    key = 'lta_' + re.sub(r'[^a-z0-9]+', '_', rec['n'].lower()).strip('_')[:40]
    lta_profiles[key] = pf
    lta_ok += 1
    return key


# ------------------------------------------------------------------ car parks
cps, used, lta_seen = [], set(), {}


def add(rec, pf=None):
    rec['a'], rec['o'] = round(rec['a'], 5), round(rec['o'], 5)
    if pf:
        rec['p'] = pf
        used.add(pf)
    cps.append(rec)


for r in D['rich']:
    if r['c'] != 'SG' and r['src'] != 'mall':
        continue
    base = {'n': r['n'], 'a': r['la'], 'o': r['lo']}
    if r['c'] == 'MY':
        base['my'] = 1
    if r.get('lp') in ('street', 'manual'):
        base['ap'] = 1          # approximate pin
    if r['src'] == 'hdb':
        base.update(t='hdb', h=[r['code'], r.get('ca', 0), int(r['np']), r['fp'], r['st'],
                               'E' if 'Electronic' in r['sys'] else 'C', r['k'], r['gh']])
        add(base, r.get('pf'))
    elif r['src'] == 'jtc':
        base.update(t='jtc', x=(r.get('rt') or {}).get('Car', ''), op=r.get('op', ''), pg=r.get('pg'))
        if r.get('season'):
            base['s'] = r['season']
        if r.get('note'):
            base['nt'] = r['note']
        add(base, r.get('pf'))
    else:
        k = r.get('k', '')
        t = 'airport' if 'Airport' in k else 'hotel' if 'Hotel' in k else 'attr' if 'Attraction' in k else \
            'mall' if 'Mall' in k else 'bldg'
        base['t'] = t
        if r.get('rates'):
            base['r'] = r['rates']
            base['src'] = r.get('srcs', [])
        if r.get('flag'):
            base['fl'] = r['flag']
        if r.get('note'):
            base['nt'] = r['note']
        pf = r.get('pf')
        if r.get('lta'):
            base['l'] = r['lta']
            if not pf:
                pf = lta_profile(r['lta'][0])
                if pf:
                    base['lp'] = 1      # price from the (older) LTA list
        if base.get('l') and not base.get('r'):
            # LTA lists some hotels twice (under "Hotels" and their area) with slightly different names/notes:
            # same spot (~100 m) and the same parsed prices means it is the same car park
            sig = json.dumps(lta_profiles[pf], sort_keys=True) if pf else json.dumps(base['l'][0]['rows'], sort_keys=True)
            key = (round(base['a'], 3), round(base['o'], 3), sig)
            if key in lta_seen:
                old = cps[lta_seen[key]]
                if old.get('ap') and not base.get('ap'):    # keep the entry with the exact pin
                    base['aka'] = [old['n']] + old.get('aka', [])
                    add(base, pf)
                    cps[lta_seen[key]] = cps.pop()
                else:
                    old.setdefault('aka', []).append(base['n'])
                continue
            lta_seen[key] = len(cps)
        add(base, pf)

for a in D['osm']:
    la, lo, ni, fl, reg, cap, opi, cc = a[:8]
    if cc:          # Malaysia: no place search there, so only the hand-checked malls are included
        continue
    flags, _, fee = str(fl).partition('|')
    if 'M' in flags:
        continue    # motorcycle-only
    rec = {'n': D['osmNames'][ni] if ni >= 0 else '', 'a': la, 'o': lo, 't': 'street' if flags[:1] == 't' else 'osm'}
    if fee:
        rec['f'] = fee
    if len(a) > 8:
        rec['ft'] = a[8]
    if cap:
        rec['cap'] = cap
    if 'C' in flags:
        rec['cu'] = 1
    if 'X' in flags:
        rec['pl'] = 1
    add(rec)

profiles = {k: D['profiles'][k] for k in used if k in D['profiles']}
profiles.update({k: v for k, v in lta_profiles.items() if k in used})

# ------------------------------------------------------------------ place search (gazetteer)
div = pq.read_table(CACHE / 'divisions.parquet').to_pylist()
sg_shape = prep(unary_union([wkb.loads(d['geometry']) for d in div if d['subtype'] == 'country' and d['country'] == 'SG']))

CAT = {}
for code, cats in {
    'mall': 'shopping_mall department_store superstore warehouse_club_store',
    'shop': 'shopping',
    'food': 'restaurant casual_eatery cafe coffee_shop food_court fast_food_restaurant bar market farmers_market '
            'food_truck_stand food_and_beverage_store non_alcoholic_beverage_venue',
    'med': 'hospital emergency_department outpatient_care_facility primary_care_or_general_clinic specialized_medical_facility',
    'edu': 'college_university education place_of_learning elementary_school high_school middle_school campus_building '
           'educational_facility research_institute',
    'mil': 'military_site military_base',
    'skip': 'train_station rail_facility_or_service public_transit_facility_or_service',  # OSM stations are used instead
    'hotel': 'hotel resort',
    'park': 'park garden nature_reserve national_park beach',
    'office': 'corporate_or_business_office',
    'pray': 'christian_place_of_worship buddhist_place_of_worship hindu_place_of_worship muslim_place_of_worship '
            'jewish_place_of_worship place_of_worship religious_landmark cemetery',
    'sport': 'stadium_arena sport_or_fitness_facility swimming_pool golf_course gym sports_and_recreation sport_field',
    'home': 'condominium apartment senior_living_facility',
    'gov': 'government_office government_department community_and_government community_center civic_center courthouse '
           'police_station fire_station embassy library',
    'fun': 'museum art_gallery amusement_park amusement_attraction aquarium zoo animal_attraction science_attraction '
           'planetarium monument theatre_venue performing_arts_venue movie_theater casino cultural_center '
           'arts_and_entertainment event_venue event_or_party_service public_plaza',
    'travel': 'airport air_transport_facility_or_service ferry_service pier marina',
}.items():
    for c in cats.split():
        CAT[c] = code
CODES = ['place', 'mall', 'shop', 'food', 'med', 'edu', 'mil', 'mrt', 'hotel', 'park', 'office', 'pray', 'sport',
         'home', 'gov', 'fun', 'travel', 'street', 'carpark', 'bus']
STRONG = {'mall', 'med', 'edu', 'mil', 'mrt', 'bus', 'hotel', 'park', 'gov', 'fun', 'travel', 'sport'}

places = []
for r in pq.read_table(CACHE / 'sg_places.parquet').to_pylist():
    name = re.sub(r'\s+', ' ', ((r['names'] or {}).get('primary') or '')).strip()
    if not name or not re.search(r'[A-Za-z]', name) or len(name) > 70:
        continue
    code = CAT.get(r['basic_category'], 'place')
    conf = r['confidence'] or 0
    if code == 'skip' or re.match(r'bus stop', name, re.I):
        continue
    if not ((code in STRONG and conf >= 0.5) or (code != 'place' and conf >= 0.9) or conf >= 0.97):
        continue
    g = wkb.loads(r['geometry'])
    if not sg_shape.contains(g):
        continue
    places.append((name, g.y, g.x, code, conf))

# MRT/LRT stations, bus interchanges and ferry terminals from OpenStreetMap (Overture's places put some of these
# in the wrong spot, e.g. an "Aljunied MRT" at City Hall)
st_pts = collections.defaultdict(list)
for r in pq.read_table(CACHE / 'sg_transit.parquet').to_pylist():
    if r['class'] not in ('subway_station', 'railway_station', 'bus_station', 'ferry_terminal'):
        continue
    name = re.sub(r'\s+', ' ', ((r['names'] or {}).get('primary') or '')).strip()
    if len(name) < 3 or re.fullmatch(r'[A-Z](?: (?:North|South|East|West))?', name):
        continue    # Changi Airport Skytrain stops "A", "B", "A South"…
    g = wkb.loads(r['geometry'])
    pt = g if g.geom_type == 'Point' else g.representative_point()
    if sg_shape.contains(pt):
        st_pts[(name, r['class'])].append((pt.y, pt.x))
stations = []
for (name, cls), pts in sorted(st_pts.items()):
    la, lo = statistics.median(p[0] for p in pts), statistics.median(p[1] for p in pts)
    if cls in ('subway_station', 'railway_station'):
        kind = 'MRT' if cls == 'subway_station' else 'LRT'
        base = re.sub(r'\s+(MRT|LRT)(\s+Station)?$', '', name, flags=re.I)
        stations.append([f'{base} {kind}', round(la, 5), round(lo, 5)])
        places.append((f'{base} {kind} Station', la, lo, 'mrt', 1.0))
    elif cls == 'bus_station':
        places.append((name if re.search(r'interchange|terminal|hub|station', name, re.I) else name + ' Bus Interchange', la, lo, 'bus', 0.95))
    else:
        places.append((name if re.search(r'terminal|ferry|pier|jetty', name, re.I) else name + ' Ferry Terminal', la, lo, 'travel', 0.95))

# HDB block / street names: centre of each street's address points
by_street = collections.defaultdict(list)
for r in pq.read_table(CACHE / 'sg_addresses.parquet', columns=['street', 'geometry']).to_pylist():
    if r['street']:
        g = wkb.loads(r['geometry'])
        by_street[r['street'].strip()].append((g.y, g.x))
for street, pts in by_street.items():
    if len(pts) < 3:
        continue
    nice = ' '.join(w if re.fullmatch(r'\d+[A-Z]?', w) else w.capitalize() for w in street.split())
    places.append((nice, statistics.median(p[0] for p in pts), statistics.median(p[1] for p in pts), 'street', 0.8))

# hand-checked malls (incl. Malaysia) are destinations too
for c in cps:
    if c['t'] in ('mall', 'airport') and c.get('r'):
        places.append((c['n'], c['a'], c['o'], 'mall' if c['t'] == 'mall' else 'travel', 1.0))

# de-duplicate: same name within ~300 m, keep the most confident
norm = lambda s: re.sub(r'[^a-z0-9]+', ' ', s.lower()).strip()
places.sort(key=lambda p: -p[4])
seen = collections.defaultdict(list)
gaz = []
for name, la, lo, code, conf in places:
    k = norm(name)
    if any(abs(la - a) < 0.003 and abs(lo - b) < 0.003 for a, b in seen[k]):
        continue
    seen[k].append((la, lo))
    gaz.append((name, la, lo, code))
gaz.sort(key=lambda g: (CODES.index(g[3]) if g[3] in STRONG else 99, g[0]))

data = {
    'built': datetime.date.today().isoformat(),
    'checked': D['curatedChecked'],
    'overture': D['overture'],
    'profiles': profiles,
    'cp': cps,
    'gn': '\n'.join(g[0].replace('\n', ' ') for g in gaz),
    'gc': [v for g in gaz for v in (round(g[1] * 1e5), round((g[2] - 100) * 1e5))],
    'gk': ''.join(chr(97 + CODES.index(g[3])) for g in gaz),
    'codes': CODES,
    'st': stations,
}

blob = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
tpl = (ROOT / 'compare' / 'template.html').read_text()
engine = (ROOT / 'compare' / 'engine.js').read_text()
for marker in ('/*__ENGINE__*/', '/*__DATA__*/'):
    assert tpl.count(marker) == 1, marker
html = tpl.replace('/*__ENGINE__*/', engine).replace('/*__DATA__*/', 'window.PKC=' + blob + ';')
OUT.parent.mkdir(exist_ok=True)
OUT.write_text(html)
n_priced = sum(1 for c in cps if c.get('p'))
print(f'wrote {OUT} ({OUT.stat().st_size / 1e6:.2f} MB)')
print(f'car parks {len(cps)} (with prices {n_priced}), LTA parsed {lta_ok} / not {lta_bad}, '
      f'places {len(gaz)}, stations {len(stations)}, profiles {len(profiles)}')
