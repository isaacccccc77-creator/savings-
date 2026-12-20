#!/usr/bin/env python3
"""Bundle ParkKaki into one self-contained file, dist/parkkaki.html, with the car park data,
Leaflet, styles and icon inlined. Handy for sharing or opening straight from disk.

Map tiles, live HDB lots and location still need an internet connection, and browsers only
allow location on https:// pages or localhost (a file opened from disk may be refused).

Usage: python3 build-single.py
"""
import base64, pathlib, re

root = pathlib.Path(__file__).parent
html = (root / 'index.html').read_text()


def inline_js(path):
    js = (root / path).read_text()
    return js.replace('</script', '<\\/script')  # can't close the <script> element early


app = inline_js('app.js')
# No sw.js / manifest next to a single file, so drop the service worker registration
app = re.sub(r"\n  if \('serviceWorker' in navigator.*?\n  \}\n", "\n", app, flags=re.S)
assert 'serviceWorker' not in app

for css in ('vendor/leaflet.css', 'vendor/MarkerCluster.css', 'styles.css'):
    tag = f'<link rel="stylesheet" href="{css}" />'
    assert tag in html, tag
    html = html.replace(tag, f'<style>\n{(root / css).read_text()}\n</style>')
for js in ('vendor/leaflet.js', 'vendor/leaflet.markercluster.js', 'data/carparks.js'):
    tag = f'<script src="{js}"></script>'
    assert tag in html, tag
    html = html.replace(tag, f'<script>\n{inline_js(js)}\n</script>')
html = html.replace('<script src="app.js"></script>', f'<script>\n{app}\n</script>')

icon = 'data:image/svg+xml;base64,' + base64.b64encode((root / 'icon.svg').read_bytes()).decode()
html = html.replace('<link rel="manifest" href="manifest.webmanifest" />\n', '')
html = html.replace('href="icon.svg"', f'href="{icon}"')
for ref in ('styles.css"', 'src="app.js"', 'icon.svg', 'manifest.webmanifest', 'src="vendor/', 'src="data/'):
    assert ref not in html, ref

out = root / 'dist' / 'parkkaki.html'
out.parent.mkdir(exist_ok=True)
out.write_text(html)
print(f'wrote {out} ({out.stat().st_size / 1e6:.2f} MB)')
