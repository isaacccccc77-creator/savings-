# 🅿️ ParkKaki: car parks in Singapore & Malaysia

ParkKaki ("kaki" means buddy) is a map of car parks across Singapore and Malaysia. It follows your
location, shows what each car park charges and estimates what you'll pay before you drive in.
It's plain HTML/CSS/JS with no sign-up and no server. Your saved car parks and parking timer
stay on your device.

## What it does

| | |
|---|---|
| 🗺️ **About 16,000 car parks on one map** | HDB, JTC, malls, offices, hotels, attractions, street parking and motorcycle bays, clustered so the map stays fast. |
| 📍 **Tracks your location** | A blue dot with a heading cone. Tap the arrow to follow you as you drive. The list re-sorts to what's nearest. |
| 🟢 **Live HDB lots** | Free lots for about 2,000 HDB car parks from data.gov.sg, refreshed every 2 minutes. Pins get a green, amber or red dot. |
| 💸 **Rates and a cost estimator** | Pick your arrival time and how long you'll stay. The estimate follows the published rules: time bands, per-entry charges, daily and night caps, free Sundays, the HDB 15-minute grace period and per-minute electronic charging. |
| 🏷️ **"Cheapest for 2 h"** | Sort nearby car parks by what *your* stay would cost, not just by the hourly rate. |
| 🆓 **Free now** | Shows only car parks that are free right now, such as most HDB car parks on Sundays and public holidays, or some JTC estates on Sundays. Tick **PH** for public holiday rates. |
| ⏱️ **"I parked here"** | Starts a timer, drops a car pin, shows the running cost, and has **Find my car** for the walk back. |
| ⭐ **Saved car parks**, 🔗 **share links**, 🧭 **Google Maps / Waze / Apple Maps** buttons | |
| 🌗 **Dark and light themes**, 📱 **installable** as an app, works offline (apart from map tiles and live lots) | |

## What's on the map (data built 20 Dec 2026)

| Source | Count | Rates |
|---|---|---|
| **HDB** car parks ([data.gov.sg](https://data.gov.sg/datasets/d_23f946fa557947f93a8043bbef41dd09/view)) | 2,276 | HDB's published rules ([HDB](https://www.hdb.gov.sg/car-parks/shortterm-parking/electronic-parking)): $0.60/30 min, or $1.20/30 min Mon–Sat 7am–5pm in the Central Area. Day cap $12 ($20 Central). Night cap $5 and whole-day (7am–7am) cap for Night Parking Scheme car parks. Free parking on Sundays and public holidays where the car park takes part. Short-term hours and gantry height per car park. |
| **JTC** industrial car parks (JTC carpark details PDF, Jan 2025) | 125 | Exact rates for cars, motorcycles and heavy vehicles, plus season rates and operator. Car rates feed the estimator. |
| **Buildings, hotels & attractions** ([LTA OneMotoring rates on data.gov.sg](https://data.gov.sg/datasets/d_9f6056bdb6b1dfba57f063593e4f34ae/view)) | 297 | Shown as published. ⚠️ Many entries are years old (some still show 7% GST prices like $1.07), and the app says so. |
| **Malls & airports**, hand-checked (KL, Selangor, Johor, Penang, Changi and others) | 29 | Checked against official mall pages and parking blogs. Car parks where sources disagree are marked **Check rates**. |
| **OpenStreetMap** car parks, street parking and motorcycle bays (via [Overture Maps](https://overturemaps.org) 2026-12-16.0) | ~12,600 | A price only where mappers added one. Otherwise there's a guide to the usual council or HDB rates for that state. |
| **Other parking places** (Overture places) | ~660 | None |

Private, permit-only and staff-only car parks from OpenStreetMap are left out. So are points
that duplicate a car park with better data.

### Accuracy, honestly

- **No app has every car park.** OpenStreetMap is very good in Singapore and the Klang Valley but
  patchier in smaller Malaysian towns. Many OSM car parks have no name or price. You can add them at
  [openstreetmap.org](https://www.openstreetmap.org); they'll appear here after the next data rebuild.
- **Rates change.** Every car park lists its sources and a date. The sign at the entrance always wins.
- **Malaysian street parking** is run by each council (DBKL, MBPJ, MBSA, MBJB, MBPP and others) and
  paid with apps such as Flexi Parking, Smart Selangor or JomParking. ParkKaki shows the usual council
  rate for the state as a guide.
- Grace periods (except HDB's), promotions, validation and app discounts aren't included in estimates.

## Using it

Open `index.html` through any web server, or put it on GitHub Pages (below). Location only works
on `https://` or `localhost`.

```bash
cd parkkaki
python3 -m http.server 8000     # then open http://localhost:8000
```

**`dist/parkkaki.html`** is the whole app in one file (about 1.8 MB) for sharing. Map tiles and live
lots still need internet. Some browsers block location for files opened straight from disk.

### Put it on your phone with GitHub Pages

1. Open the repo's [Pages settings](https://github.com/isaacccccc77-creator/savings-/settings/pages).
   Under **Source** choose **Deploy from a branch**, then pick the branch that holds ParkKaki
   (`claude/amazing-hawking-3c3lge`; this repo has no `main` branch) and folder `/ (root)`. Click **Save**.
2. After a minute or two (progress shows under the repo's **Actions** tab) the app is at
   `https://isaacccccc77-creator.github.io/savings-/parkkaki/` and Miles Apart at `https://isaacccccc77-creator.github.io/savings-/`.
3. On the phone: **Safari → Share → Add to Home Screen**, or **Chrome → ⋮ → Install app**.

> Streamlit or other iframe hosts usually block location access, so use GitHub Pages (or any
> HTTPS static host) for ParkKaki.

## Rebuilding the data

The scripts in `tools/` rebuild `data/carparks.js` from scratch. Downloads go to `tools/.cache/`,
which git ignores.

```bash
pip install pyarrow shapely pyproj pdfplumber
cd parkkaki/tools
python3 fetch_overture.py 2026-12-16.0          # OSM car parks, places, SG/MY outlines, SG addresses
python3 fetch_sg_gov.py                         # HDB car park list + LTA rates (data.gov.sg)
python3 parse_jtc.py jtc_carpark-details_jan-2025.pdf .cache/sg_addresses.parquet .cache/jtc.json
python3 geocode_lta.py                          # puts LTA-listed car parks on the map
python3 build_data.py                           # writes ../data/carparks.js
cd .. && python3 build-single.py                # refreshes dist/parkkaki.html
```

| File | What it's for |
|---|---|
| `tools/curated.json` | Hand-checked mall and airport rates, with sources and the date checked, plus the per-state guides to council rates. Edit this to add or fix a mall. Optional `profile` drives the estimator. |
| `tools/jtc_geocode_hints.json` | Where to pin JTC car parks whose PDF address doesn't match a map address. |
| `tools/lta_geocode_overrides.json` | Hand-set pins for LTA-listed car parks. `null` keeps a closed or ambiguous one off the map. |

### Rate profiles (for the estimator)

Profiles live in `PK_DATA.profiles`. Days use `1`=Mon … `7`=Sun and `8`=public holiday.

- `sched`: time segments `{f, t}` in minutes from midnight (a segment can wrap past midnight).
  Each segment's `k` is `r` (rate `p` per `u` minutes, `m:1` = charged by the minute), `e` (per entry),
  `f` (free) or `x` (no short-term parking). `c` is a cap, shared across segments with the same `cg`.
  Optional `cycle: {s, c}` caps each 24 h from minute `s`, and optional `grace` makes short stays free.
- `tier`: steps `{n, m, p}` meaning "`n` blocks of `m` minutes at `p` each", with an optional daily `cap`.

## Credits

Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) (ODbL), via
[Overture Maps](https://overturemaps.org). Tiles © [CARTO](https://carto.com/attributions).
HDB and LTA data from [data.gov.sg](https://data.gov.sg) under the
[Singapore Open Data Licence](https://data.gov.sg/open-data-licence). JTC rates from JTC's published
car park details. [Leaflet](https://leafletjs.com) and
[Leaflet.markercluster](https://github.com/Leaflet/Leaflet.markercluster) (BSD-2 / MIT, licences in `vendor/`).
Mall rates were compiled from the pages linked on each car park.
