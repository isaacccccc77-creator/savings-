#!/usr/bin/env python3
"""Download the open map data ParkKaki is built from (Overture Maps, which republishes OpenStreetMap
and other open sources) for Singapore + Malaysia into tools/.cache/.

  * base/infrastructure  - every OpenStreetMap car park (amenity=parking / motorcycle_parking)
  * places/place          - parking POIs (Overture places, category 'parking')
  * divisions/division_area - SG/MY country + state outlines (to drop Indonesia/Thailand/Brunei points)
  * addresses/address     - Singapore address points (to place JTC carparks on the map)

Needs: pip install pyarrow   (reads straight from the public S3 bucket, no account needed)
Usage: python3 fetch_overture.py [release]      e.g. 2026-12-16.0 (default)
"""
import os, pathlib, sys

import pyarrow.compute as pc
import pyarrow.dataset as ds
import pyarrow.fs as pafs
import pyarrow.parquet as pq

RELEASE = sys.argv[1] if len(sys.argv) > 1 else '2026-12-16.0'
CACHE = pathlib.Path(__file__).parent / '.cache'
CACHE.mkdir(exist_ok=True)
proxy = os.environ.get('HTTPS_PROXY') or os.environ.get('https_proxy')
fs = pafs.S3FileSystem(anonymous=True, region='us-west-2', **({'proxy_options': proxy} if proxy else {}))
ROOT = f'overturemaps-us-west-2/release/{RELEASE}'

# lon 99.5-119.5, lat 0.7-7.6 covers Peninsular Malaysia, Singapore, Sabah, Sarawak and Labuan
BBOX = ((pc.field('bbox', 'xmin') > 99.5) & (pc.field('bbox', 'xmax') < 119.5) &
        (pc.field('bbox', 'ymin') > 0.7) & (pc.field('bbox', 'ymax') < 7.6))


def grab(theme, typ, flt, cols, out):
    d = ds.dataset(f'{ROOT}/theme={theme}/type={typ}/', filesystem=fs, format='parquet')
    cols = [c for c in cols if c in d.schema.names]
    t = d.to_table(filter=flt, columns=cols)
    pq.write_table(t, CACHE / out)
    print(f'{out}: {t.num_rows} rows')


grab('base', 'infrastructure',
     BBOX & pc.field('class').isin(['parking', 'motorcycle_parking']),
     ['id', 'geometry', 'names', 'source_tags', 'subtype', 'class', 'bbox', 'sources'], 'infra_parking.parquet')
grab('places', 'place', BBOX & (pc.field('basic_category') == 'parking'),
     ['id', 'geometry', 'names', 'basic_category', 'confidence', 'addresses', 'bbox'], 'places_parking.parquet')
grab('places', 'place',
     (pc.field('bbox', 'xmin') > 103.55) & (pc.field('bbox', 'xmax') < 104.1) &
     (pc.field('bbox', 'ymin') > 1.15) & (pc.field('bbox', 'ymax') < 1.48) & (pc.field('confidence') >= 0.4),
     ['id', 'geometry', 'names', 'basic_category', 'confidence', 'addresses'], 'sg_places.parquet')  # to place LTA-listed car parks
grab('base', 'infrastructure',
     (pc.field('bbox', 'xmin') > 103.55) & (pc.field('bbox', 'xmax') < 104.1) &
     (pc.field('bbox', 'ymin') > 1.15) & (pc.field('bbox', 'ymax') < 1.48) & (pc.field('subtype') == 'transit'),
     ['id', 'geometry', 'names', 'subtype', 'class', 'source_tags'], 'sg_transit.parquet')  # MRT/LRT stations for the compare page
grab('divisions', 'division_area',
     pc.field('subtype').isin(['country', 'region']) & pc.field('country').isin(['SG', 'MY']),
     ['id', 'geometry', 'country', 'subtype', 'class', 'names', 'region'], 'divisions.parquet')
grab('addresses', 'address',
     (pc.field('country') == 'SG') & (pc.field('bbox', 'xmin') > 103.5) & (pc.field('bbox', 'xmax') < 104.2),
     ['id', 'geometry', 'number', 'street', 'postcode'], 'sg_addresses.parquet')
(CACHE / 'RELEASE').write_text(RELEASE)
