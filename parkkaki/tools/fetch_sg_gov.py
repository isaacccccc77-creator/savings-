#!/usr/bin/env python3
"""Download Singapore government open data from data.gov.sg into tools/.cache/:

  * HDB Carpark Information   (d_23f946fa557947f93a8043bbef41dd09): every HDB car park, SVY21 coordinates,
                                type, parking system, free/night parking schemes, gantry height
  * Carpark Rates (LTA OneMotoring) (d_9f6056bdb6b1dfba57f063593e4f34ae): published rates for ~350 malls,
                                offices, hotels and other major car parks (text, no coordinates)

Usage: python3 fetch_sg_gov.py
"""
import json, pathlib, time, urllib.request

CACHE = pathlib.Path(__file__).parent / '.cache'
CACHE.mkdir(exist_ok=True)
API = 'https://data.gov.sg/api/action/datastore_search?resource_id={}&limit={}&offset={}'


def fetch_all(resource_id):
    out, offset = [], 0
    while True:
        for attempt in range(5):
            try:
                with urllib.request.urlopen(API.format(resource_id, 1000, offset), timeout=60) as r:
                    j = json.load(r)
                break
            except Exception as e:  # data.gov.sg rate-limits anonymous calls: back off and retry
                print('retry', attempt, e)
                time.sleep(3 * (attempt + 1))
        else:
            raise SystemExit(f'failed to fetch {resource_id}')
        recs = j['result']['records']
        out += recs
        offset += len(recs)
        if not recs or offset >= j['result']['total']:
            return out
        time.sleep(1)


for rid, name in [('d_23f946fa557947f93a8043bbef41dd09', 'hdb_carparks.json'),
                  ('d_9f6056bdb6b1dfba57f063593e4f34ae', 'lta_rates.json')]:
    rows = fetch_all(rid)
    for r in rows:
        r.pop('_id', None)
    (CACHE / name).write_text(json.dumps(rows, ensure_ascii=False, indent=0))
    print(f'{name}: {len(rows)} rows')
