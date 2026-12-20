# 🅿️ ParkKaki: car parks in Singapore & Malaysia

ParkKaki ("kaki" means buddy) is a map of car parks across Singapore and Malaysia. It follows your
location, shows what each car park charges and estimates what you'll pay before you drive in.
It's plain HTML/CSS/JS with no sign-up and no server. Your saved car parks and parking timer
stay on your device.

There are two pages:

- **The map** (`index.html`, or `dist/parkkaki.html` as one file): every car park on a live map.
- **The comparer** (`dist/parkkaki-compare.html`, one file, works offline): type where you're going
  and it ranks the car parks around it by what your stay will cost and how far you'll walk.
  [More below](#compare-car-parks-near-where-youre-going).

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

## Compare car parks near where you're going

`dist/parkkaki-compare.html` is one self-contained file (about 2.1 MB). No map tiles and no
internet are needed, so it opens anywhere, including the Claude app's file viewer, an email
attachment or a phone's Files app.

1. **Type where you're going**: a mall, MRT station, camp, school, hospital, street or building.
   Suggestions come from about 35,000 Singapore places and every car park name, and work offline.
   Short forms work too: `mbs`, `ion`, `ttsh`, `sgh`, `nus`, `ntu`, `t3`, `rws` and others.
   **📍 Use my location** works where the browser allows it.
2. **Set your trip**: arrival time (defaults to now), how long you'll stay (30 min to 12 h),
   and **Public holiday** if it is one.
3. **Pick what matters**: **💰 Cheapest**, **⚖️ Best** (cost plus walking time) or **🚶 Closest**,
   and how far you're willing to walk (300 m to 2 km).

What you get:

- **Best pick** with its price, the walk, and how much it saves over the car park nearest your destination.
- A **radar** of the car parks around you, numbered in ranked order.
- **Ranked cards**: the rate in force when you arrive, the total for your stay, the difference from the
  cheapest, warnings (older rate, some hours not listed, customers only, approximate pin) and buttons
  for Google Maps, Waze and Apple Maps. Tap a card for its full rate table and sources.
- **Cost by length of stay** for the top six, from 1 h to 8 h, so you can see where a cheaper
  first hour stops being cheaper.
- Car parks that don't take visitors for your whole stay, and nearby car parks with no published
  price, are listed separately instead of being ranked.
- With internet, HDB cards also show free lots from data.gov.sg. Without internet that's skipped quietly.

**How "Best" ranks.** Each car park scores `cost + walking minutes × 2 (there and back) × S$0.15`.
So 5 more minutes of walking each way has to save at least S$1.50 to win. **Cheapest** uses
S$0.01 per minute, which only breaks ties. **Closest** sorts by distance. Walking time is the straight
line × 1.25 at 75 m a minute, so it's a guide, not a route. A price that leaves some hours unknown
(shown as `S$2.20+`) always ranks after complete prices and is never the best pick.

**Coverage.** 4,477 Singapore car parks, 2,603 of them with prices:

- every HDB car park, with today's HDB rules;
- 125 JTC car parks;
- 286 buildings, malls, hotels and attractions from LTA's list;
- about 1,800 OpenStreetMap car parks and street parking spots without prices.

LTA's rate text is read by `tools/lta_parse.py`. It turns 193 of those 286 car parks into prices
the page can add up. The rest are still shown, with their rate text, but aren't ranked.
Malaysia is covered for the 23 hand-checked Malaysian malls only, because there's no offline place search there yet.

⚠️ LTA's list is years old (some prices still include 7% GST, like $1.07), and every LTA price says
**older LTA rate**. Check the sign before you drive in.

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
python3 fetch_overture.py 2026-12-16.0          # OSM car parks, places, stations, SG/MY outlines, SG addresses
python3 fetch_sg_gov.py                         # HDB car park list + LTA rates (data.gov.sg)
python3 parse_jtc.py jtc_carpark-details_jan-2025.pdf .cache/sg_addresses.parquet .cache/jtc.json
python3 geocode_lta.py                          # puts LTA-listed car parks on the map
python3 build_data.py                           # writes ../data/carparks.js
python3 build_compare.py                        # writes ../dist/parkkaki-compare.html
cd .. && python3 build-single.py                # refreshes dist/parkkaki.html
node compare/engine.test.js                     # checks the price engine against hand-worked stays
```

| File | What it's for |
|---|---|
| `tools/curated.json` | Hand-checked mall and airport rates, with sources and the date checked, plus the per-state guides to council rates. Edit this to add or fix a mall. Optional `profile` drives the estimator. |
| `tools/jtc_geocode_hints.json` | Where to pin JTC car parks whose PDF address doesn't match a map address. |
| `tools/lta_geocode_overrides.json` | Hand-set pins for LTA-listed car parks. `null` keeps a closed or ambiguous one off the map. |
| `tools/lta_parse.py` | Reads LTA's free-text rates ("7am-5pm: $2.20 for 1st hr; $1.10 for sub. ½ hr") into rate profiles. `python3 lta_parse.py` prints how many it can read. Anything ambiguous is left unparsed rather than guessed. |
| `tools/build_compare.py` | Builds the comparer: car parks, rate profiles, the place list and stations, packed into `compare/template.html` with `compare/engine.js`. |
| `compare/engine.js` | Works out what a stay costs from a rate profile. `compare/engine.test.js` checks it. |

### Rate profiles (for the estimator)

Profiles live in `PK_DATA.profiles`. Days use `1`=Mon … `7`=Sun and `8`=public holiday.

- `sched`: time segments `{f, t}` in minutes from midnight (a segment can wrap past midnight).
  Each segment's `k` is `r` (rate `p` per `u` minutes, `m:1` = charged by the minute), `e` (per entry),
  `f` (free) or `x` (no short-term parking). The comparer also uses `t` (tiered `steps`, as in `tier`
  below, e.g. "first hour $2.20, then $1.10 per 30 min"). `c` is a cap, shared across segments with the same `cg`.
  Optional `cycle: {s, c}` caps each 24 h from minute `s`, and optional `grace` makes short stays free.
- `tier`: steps `{n, m, p}` meaning "`n` blocks of `m` minutes at `p` each", with an optional daily `cap`.

## Credits

Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) (ODbL), via
[Overture Maps](https://overturemaps.org). Tiles © [CARTO](https://carto.com/attributions).
Stations and places for the comparer's search are from Overture Maps (OSM and Overture places).
HDB and LTA data from [data.gov.sg](https://data.gov.sg) under the
[Singapore Open Data Licence](https://data.gov.sg/open-data-licence). JTC rates from JTC's published
car park details. [Leaflet](https://leafletjs.com) and
[Leaflet.markercluster](https://github.com/Leaflet/Leaflet.markercluster) (BSD-2 / MIT, licences in `vendor/`).
Mall rates were compiled from the pages linked on each car park.
