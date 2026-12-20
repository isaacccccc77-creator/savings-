/* ParkKaki: car parks across Singapore & Malaysia.
   Plain JS + Leaflet. Data comes from data/carparks.js (window.PK_DATA, built by tools/build_data.py). */
(() => {
  'use strict';

  const D = window.PK_DATA;
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const store = {
    get(k, d) { try { const v = localStorage.getItem('pk_' + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem('pk_' + k, JSON.stringify(v)); } catch { /* storage full or blocked */ } },
    del(k) { try { localStorage.removeItem('pk_' + k); } catch { /* ignore */ } },
  };
  // In-app HTML viewers run pages in a sandbox where changing the URL throws, so never let it break the UI
  const setHash = h => { try { history.replaceState(null, '', h); } catch { /* sandboxed viewer */ } };
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  if (!D) {
    document.body.insertAdjacentHTML('beforeend', '<p style="position:fixed;inset:40% 20px auto;text-align:center;z-index:9999">Car park data failed to load. Please refresh.</p>');
    return;
  }

  // ------------------------------------------------------------------ constants
  const SRC = {
    hdb: { label: 'HDB', color: 'var(--hdb)' },
    jtc: { label: 'JTC', color: 'var(--jtc)' },
    mall: { label: 'Mall / building', color: 'var(--mall)' },
    osm: { label: 'Car park', color: 'var(--osm)' },
    street: { label: 'Street parking', color: 'var(--street)' },
    moto: { label: 'Motorcycle', color: 'var(--moto)' },
  };
  const OSM_TYPE = { s: 'Surface car park', m: 'Multi-storey car park', u: 'Underground car park', t: 'Street parking', r: 'Rooftop car park', c: 'Covered car park', g: 'Garage parking' };
  const DAY_MS = 864e5;
  const GOV = {
    hdbInfo: 'https://data.gov.sg/datasets/d_23f946fa557947f93a8043bbef41dd09/view',
    hdbLive: 'https://api.data.gov.sg/v1/transport/carpark-availability',
    hdbRates: 'https://www.hdb.gov.sg/car-parks/shortterm-parking/electronic-parking',
    jtcPdf: 'https://www.jtc.gov.sg/-/media/project/jtc-cx/corpweb/assets/get-help/season-parking/jtc_carpark-details_jan-2025.pdf',
    lta: 'https://data.gov.sg/datasets/d_9f6056bdb6b1dfba57f063593e4f34ae/view',
  };

  // ------------------------------------------------------------------ state
  const S = {
    theme: store.get('theme', 'dark'),
    f: Object.assign({ SG: true, MY: true }, store.get('filters', {})),
    sort: 'near', dur: store.get('dur', 120), ph: false, tab: 'near',
    me: null, follow: false, watchId: null,
    live: {}, liveAt: null,
    sel: null,
    favs: store.get('favs', []),
    parked: store.get('parked', null),
  };

  // ------------------------------------------------------------------ build the unified list
  const CP = [];
  const byId = new Map();
  function add(o) { o.i = CP.length; CP.push(o); byId.set(o.id, o); }

  for (const r of D.rich) {
    add({ id: r.id, n: r.n, la: r.la, lo: r.lo, c: r.c, src: r.src, reg: r.r, pf: r.pf, d: r, rich: true });
  }
  D.osm.forEach((a, idx) => {
    const [la, lo, ni, fl, reg, cap, opi, cc, feeText] = a;
    const [flags, fee] = String(fl).split('|');
    const t = flags.replace(/[^smutrcg]/g, '')[0] || '';
    const moto = flags.includes('M');
    const src = moto ? 'moto' : t === 't' ? 'street' : 'osm';
    const name = ni >= 0 ? D.osmNames[ni] : '';
    add({
      id: 'o' + idx, n: name || (moto ? 'Motorcycle parking' : OSM_TYPE[t] || 'Car park'), named: !!name,
      la, lo, c: cc ? 'MY' : 'SG', src, reg, t, fee: fee || '', feeText, cap, op: opi >= 0 ? D.osmNames[opi] : '',
      cust: flags.includes('C'), pr: flags.includes('P'), place: flags.includes('X'),
    });
  });

  const regionName = i => D.regions[i] || '';

  // ------------------------------------------------------------------ rate engine
  // Profiles: {cur, kind:'sched', sched:[{d:[1..8], segs:[{f,t,k,p,u,m,c,cg}]}], cycle:{s,c}}
  //        or {cur, kind:'tier',  sched:[{d:[...], steps:[{n,m,p}], cap}]}
  // Day codes: 1=Mon … 7=Sun, 8=public holiday. Later schedule entries override earlier ones.
  const P = D.profiles;
  const wdOf = date => (date.getDay() || 7);

  function pickSched(pf, code) {
    let s = null;
    for (const e of pf.sched) if (e.d.includes(code)) s = e;
    if (!s && code === 8) for (const e of pf.sched) if (e.d.includes(7)) s = e;
    return s;
  }
  function segAt(pf, dayCode, prevCode, mod) {
    const y = pickSched(pf, prevCode);
    let hit = null;
    if (y) y.segs.forEach((s, k) => { if (s.f > s.t && mod < s.t) hit = { s, a: -1, k }; });
    if (hit) return hit;
    const t = pickSched(pf, dayCode);
    if (t) t.segs.forEach((s, k) => {
      if ((s.f < s.t && mod >= s.f && mod < s.t) || (s.f > s.t && mod >= s.f) || s.f === s.t) hit = { s, a: 0, k };
    });
    return hit;
  }

  /** Estimate the cost of parking `mins` minutes from `start`. ph = treat the start day as a public holiday. */
  function estimate(pfKey, start, mins, ph) {
    const pf = P[pfKey];
    if (!pf) return null;
    const res = { cost: 0, cur: pf.cur, unknown: 0, blocked: 0, free: 0, partial: false };
    if (pf.grace && mins <= pf.grace) return Object.assign(res, { grace: true });
    if (pf.kind === 'tier') {
      const s = pickSched(pf, ph ? 8 : wdOf(start));
      if (!s) return Object.assign(res, { cost: null, noDay: true });
      const once = m => {
        let rem = m, c = 0;
        for (const st of s.steps) {
          let n = st.n ?? Infinity;
          while (n-- > 0 && rem > 0) { c += st.p; rem -= st.m; }
          if (rem <= 0) break;
        }
        return c;
      };
      if (s.cap) {
        const days = Math.floor(mins / 1440);
        res.cost = days * s.cap + Math.min(s.cap, once(mins - days * 1440));
        res.capped = once(mins) > res.cost;
      } else res.cost = once(mins);
      res.cost = Math.round(res.cost * 100) / 100;
      return res;
    }
    const m0 = start.getHours() * 60 + start.getMinutes();
    const wd0 = wdOf(start);
    const code = off => (ph && off === 0) ? 8 : ((wd0 - 1 + off) % 7 + 7) % 7 + 1;
    const blocks = {}, caps = {}, cyc = {};
    let total = 0;
    for (let i = 0; i < mins; i++) {
      const abs = m0 + i, off = Math.floor(abs / 1440), mod = abs - off * 1440;
      const hit = segAt(pf, code(off), code(off - 1), mod);
      if (!hit) { res.unknown++; continue; }
      const s = hit.s, anchor = off + hit.a;
      const bk = anchor + ':' + hit.k, ck = anchor + ':' + (s.cg || hit.k);
      const n = blocks[bk] = (blocks[bk] || 0) + 1;
      let addc = 0;
      if (s.k === 'r') addc = s.m ? s.p / s.u : ((n - 1) % s.u === 0 ? s.p : 0);
      else if (s.k === 'e') addc = n === 1 ? s.p : 0;
      else if (s.k === 'x') res.blocked++;
      else if (s.k === 'f') res.free++;
      if (addc) {
        if (s.c != null) addc = Math.min(addc, Math.max(0, s.c - (caps[ck] || 0)));
        if (pf.cycle) {
          const cid = Math.floor((abs - pf.cycle.s) / 1440);
          addc = Math.min(addc, Math.max(0, pf.cycle.c - (cyc[cid] || 0)));
          cyc[cid] = (cyc[cid] || 0) + addc;
        }
        caps[ck] = (caps[ck] || 0) + addc;
        total += addc;
      }
    }
    res.cost = Math.round(total * 100) / 100;
    res.partial = res.unknown > 0;
    return res;
  }

  /** What's charged at `date` (short label for pills). */
  function nowInfo(cp, date = new Date(), ph = S.ph) {
    const pf = cp.pf && P[cp.pf];
    if (pf && pf.kind === 'sched') {
      const mod = date.getHours() * 60 + date.getMinutes();
      const wd = wdOf(date);
      const prev = wd === 1 ? 7 : wd - 1;
      const hit = segAt(pf, ph ? 8 : wd, prev, mod);
      if (!hit) return { txt: 'Not listed now', cls: 'none' };
      const s = hit.s, until = s.f > s.t && hit.a === 0 ? s.t + 1440 : s.t;
      const base = { until: until - mod };
      if (s.k === 'f') return Object.assign(base, { txt: 'FREE now', cls: 'free', free: true });
      if (s.k === 'x') return Object.assign(base, { txt: 'Season only', cls: 'closed', closed: true });
      if (s.k === 'e') return Object.assign(base, { txt: `${money(s.p, pf.cur)}/entry`, cls: 'cheap' });
      return Object.assign(base, { txt: `${money(s.p, pf.cur)}/${s.u === 60 ? 'h' : s.u + 'min'}`, cls: s.p / s.u * 60 <= 1.5 ? 'cheap' : s.p / s.u * 60 >= 4 ? 'pricey' : '', cap: s.c });
    }
    if (pf && pf.kind === 'tier') {
      const s = pickSched(pf, ph ? 8 : wdOf(date));
      if (!s) return { txt: 'See rates', cls: 'none' };
      const st = s.steps[0];
      const per = st.m === 60 ? 'h' : st.m % 60 === 0 ? `${st.m / 60}h` : `${st.m}min`;
      if (s.steps.length === 1 || !st.n) return { txt: `${money(st.p, pf.cur)}/${per}`, cls: st.p / st.m * 60 >= 4 ? 'pricey' : st.p / st.m * 60 <= 1.5 ? 'cheap' : '' };
      return { txt: `${money(st.p, pf.cur)} first ${per}`, cls: st.p / st.m * 60 <= 1.5 ? 'cheap' : '' };
    }
    if (cp.rich) return { txt: 'See rates', cls: 'none' };
    if (cp.fee === 'n') return { txt: 'Free*', cls: 'free', free: true, osm: true };
    if (cp.fee === 'y') return { txt: 'Paid', cls: 'none' };
    return { txt: 'No price listed', cls: 'none' };
  }

  function money(v, cur) {
    if (v == null) return '—';
    if (cur === 'MYR') return 'RM' + (Number.isInteger(v) ? v : v.toFixed(2));
    return 'S$' + v.toFixed(2);
  }
  const curOf = cp => (cp.pf && P[cp.pf] && P[cp.pf].cur) || (cp.c === 'MY' ? 'MYR' : 'SGD');

  // ------------------------------------------------------------------ geo helpers
  function dist(a, b, c, d) {
    const r = Math.PI / 180, x = (d - b) * r * Math.cos((a + c) / 2 * r), y = (c - a) * r;
    return 6371000 * Math.hypot(x, y);
  }
  const fmtDist = m => m < 1000 ? `${Math.round(m / 10) * 10} m` : `${(m / 1000).toFixed(m < 10000 ? 1 : 0)} km`;
  const fmtWalk = m => m <= 2500 ? ` · ${Math.max(1, Math.round(m / 80))} min walk` : '';
  const fmtDur = m => m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ' ' + (m % 60) + ' min' : ''}`;
  const fmtClock = d => d.toLocaleTimeString('en-SG', { hour: 'numeric', minute: '2-digit' }).replace(' ', '').toLowerCase();

  // ------------------------------------------------------------------ map
  const lastView = store.get('view', null);
  const map = L.map('map', { zoomControl: false, attributionControl: true, worldCopyJump: false, minZoom: 5, maxZoom: 19 })
    .setView(lastView ? [lastView[0], lastView[1]] : [1.3521, 103.8198], lastView ? lastView[2] : 12);
  map.attributionControl.setPrefix(false);
  const TILE = {
    dark: 'https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png',
    light: 'https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png',
  };
  const tiles = L.tileLayer(TILE[S.theme] || TILE.dark, {
    subdomains: 'abcd', maxZoom: 20, detectRetina: true,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> &copy; <a href="https://carto.com/attributions" target="_blank" rel="noopener">CARTO</a> · <a href="https://overturemaps.org" target="_blank" rel="noopener">Overture</a>',
  }).addTo(map);

  function applyTheme() {
    document.documentElement.dataset.theme = S.theme;
    tiles.setUrl(TILE[S.theme]);
    $('#btnTheme use').setAttribute('href', S.theme === 'dark' ? '#i-sun' : '#i-moon');
    document.querySelector('meta[name="theme-color"]').content = S.theme === 'dark' ? '#0a0c14' : '#eef1f7';
  }

  const cluster = L.markerClusterGroup({
    chunkedLoading: true, chunkInterval: 120,
    showCoverageOnHover: false, spiderfyOnMaxZoom: true, disableClusteringAtZoom: 17,
    maxClusterRadius: z => (z <= 10 ? 70 : z <= 13 ? 55 : 40),
    iconCreateFunction(c) {
      const n = c.getChildCount();
      const size = n < 25 ? 36 : n < 200 ? 44 : 54;
      return L.divIcon({ html: `<div class="cl ${n < 25 ? '' : n < 200 ? 'm' : 'l'}" style="width:${size}px;height:${size}px">${n < 1000 ? n : (n / 1000).toFixed(1) + 'k'}</div>`, className: '', iconSize: [size, size] });
    },
  });
  map.addLayer(cluster);

  const markers = new Array(CP.length);
  function liveColor(cp) {
    const lv = cp.d && cp.d.code && S.live[cp.d.code];
    if (!lv) return '';
    return lv.a === 0 ? 'var(--bad)' : (lv.a < 10 || lv.a / lv.t < 0.15) ? 'var(--warn)' : 'var(--free)';
  }
  function iconFor(cp) {
    const lc = liveColor(cp);
    const sm = !cp.rich;
    return L.divIcon({
      className: 'pin-wrap' + (S.sel === cp ? ' sel' : ''),
      html: `<div class="pin${sm ? ' sm' : ''}" style="background:${SRC[cp.src].color}"><span>${cp.src === 'moto' ? 'm' : 'P'}</span>${lc ? `<i class="lv" style="background:${lc}"></i>` : ''}</div>`,
      iconSize: sm ? [20, 20] : [30, 30], iconAnchor: sm ? [3, 20] : [4, 30],
    });
  }
  function markerFor(cp) {
    let m = markers[cp.i];
    if (!m) {
      m = markers[cp.i] = L.marker([cp.la, cp.lo], { icon: iconFor(cp), title: cp.n, keyboard: false, riseOnHover: true });
      m.on('click', () => openDetail(cp));
    }
    return m;
  }
  function refreshIcon(cp) { if (markers[cp.i]) markers[cp.i].setIcon(iconFor(cp)); }

  // ------------------------------------------------------------------ filters
  const TYPE_KEYS = ['hdb', 'jtc', 'mall', 'multi', 'street', 'moto'];
  function passes(cp, now) {
    if (!S.f[cp.c]) return false;
    const types = TYPE_KEYS.filter(k => S.f[k]);
    if (types.length) {
      const ok = types.some(k => (k === 'multi' ? (cp.t === 'm' || cp.t === 'u' || (cp.src === 'hdb' && /multi|basement/i.test(cp.d.k))) : cp.src === k));
      if (!ok) return false;
    }
    if (S.f.rates && !(cp.pf || cp.rich || cp.feeText)) return false;
    if (S.f.free && !nowInfo(cp, now).free) return false;
    return true;
  }
  let visible = [];
  function applyFilters() {
    const now = new Date();
    visible = CP.filter(cp => passes(cp, now));
    cluster.clearLayers();
    cluster.addLayers(visible.map(markerFor));
    store.set('filters', S.f);
    renderList();
  }

  // ------------------------------------------------------------------ list
  function refPoint() {
    const c = map.getCenter();
    if (S.me && (S.follow || dist(S.me.lat, S.me.lon, c.lat, c.lng) < 1500)) return { la: S.me.lat, lo: S.me.lon, me: true };
    return { la: c.lat, lo: c.lng, me: false };
  }
  let listLimit = 40;
  function renderList() {
    if (S.tab === 'saved') return renderSaved();
    const ref = refPoint();
    $('#listTitle').textContent = ref.me ? 'Near you' : 'Near map centre';
    const withD = [];
    for (const cp of visible) {
      const dd = dist(ref.la, ref.lo, cp.la, cp.lo);
      if (dd < 8000) withD.push([dd, cp]);
    }
    if (!withD.length) {
      // nothing close: nearest few anywhere
      for (const cp of visible) withD.push([dist(ref.la, ref.lo, cp.la, cp.lo), cp]);
    }
    withD.sort((a, b) => a[0] - b[0]);
    const now = new Date();
    let rows;
    if (S.sort === 'cheap') {
      rows = withD.slice(0, 150).map(([dd, cp]) => [dd, cp, cp.pf ? estimate(cp.pf, now, S.dur, S.ph) : null]);
      const key = r => {
        const e = r[2];
        if (e && e.cost != null && !e.blocked) return e.cost;
        if (!e && r[1].fee === 'n') return 0.001; // marked free on OpenStreetMap, unconfirmed
        return Infinity;
      };
      rows.sort((a, b) => key(a) - key(b) || a[0] - b[0]);
    } else {
      rows = withD.slice(0, listLimit).map(([dd, cp]) => [dd, cp, cp.pf ? estimate(cp.pf, now, S.dur, S.ph) : null]);
    }
    rows = rows.slice(0, listLimit);
    const within1k = withD.filter(r => r[0] <= 1000).length;
    $('#listSub').textContent = visible.length
      ? `${within1k} within 1 km · ${visible.length.toLocaleString()} on the map`
      : 'No car parks match these filters';
    const ol = $('#list');
    ol.innerHTML = rows.length ? rows.map(([dd, cp, e], k) => itemHTML(cp, dd, e, k)).join('')
      + (withD.length > listLimit ? `<li class="more"><button class="pill-btn ghost" id="btnMore">Show more</button></li>` : '')
      : `<li class="empty">No car parks here with these filters.<br>Try zooming out or turning filters off.</li>`;
    const more = $('#btnMore');
    if (more) more.onclick = () => { listLimit += 40; renderList(); };
  }
  function itemHTML(cp, dd, e, k) {
    const ni = nowInfo(cp);
    let price, cls;
    if (e && e.cost != null) {
      price = e.cost === 0 && !e.blocked ? 'FREE' : money(e.cost, e.cur) + (e.partial ? '+' : '');
      cls = e.blocked ? 'closed' : e.cost === 0 ? 'free' : (e.cost / (S.dur / 60) <= 1.5 ? 'cheap' : e.cost / (S.dur / 60) >= 4 ? 'pricey' : '');
      if (e.blocked) price = 'Season only';
    } else { price = ni.txt; cls = ni.cls; }
    const lv = cp.d && cp.d.code && S.live[cp.d.code];
    const lc = liveColor(cp);
    const sub = [
      cp.src === 'osm' ? (cp.place ? 'Parking' : !cp.named ? 'Unnamed' + (cp.cap ? `, ${cp.cap} lots` : '') : OSM_TYPE[cp.t] || 'Car park')
        : cp.d && cp.d.k && cp.src === 'mall' ? cp.d.k : SRC[cp.src].label,
      lv ? `${lv.a} lots free` : '',
      cp.c === 'MY' ? regionName(cp.reg) : (cp.d && cp.d.code ? cp.d.code : ''),
      e && e.cost != null && !e.blocked ? `${fmtDur(S.dur)}` : '',
    ].filter(Boolean).join(' · ');
    return `<li class="item" tabindex="0" data-i="${cp.i}" style="animation-delay:${Math.min(k, 12) * 25}ms">
      <div class="badge-p" style="background:${SRC[cp.src].color}">${cp.src === 'moto' ? 'm' : 'P'}${lc ? `<i class="live" style="background:${lc}"></i>` : ''}</div>
      <div class="mid"><div class="name">${esc(cp.n)}</div><div class="sub">${esc(sub)}</div></div>
      <div class="right"><span class="price ${cls}">${esc(price)}</span><span class="dist">${fmtDist(dd)}</span></div>
    </li>`;
  }
  function renderSaved() {
    $('#listTitle').textContent = 'Saved car parks';
    const ref = refPoint();
    const favs = S.favs.map(f => byId.get(f.id) || Object.assign({ stale: true }, f));
    $('#listSub').textContent = favs.length ? `${favs.length} saved on this device` : 'Tap ☆ on a car park to save it here';
    $('#list').innerHTML = favs.length ? favs.map((cp, k) => cp.stale
      ? `<li class="item" data-stale="${esc(cp.id)}"><div class="badge-p" style="background:var(--muted)">P</div><div class="mid"><div class="name">${esc(cp.n)}</div><div class="sub">No longer in the data · tap to remove</div></div></li>`
      : itemHTML(cp, dist(ref.la, ref.lo, cp.la, cp.lo), cp.pf ? estimate(cp.pf, new Date(), S.dur, S.ph) : null, k)).join('')
      : `<li class="empty">Nothing saved yet ⭐</li>`;
    $('#savedCount').textContent = S.favs.length || '';
  }

  // ------------------------------------------------------------------ detail
  let calcTimer = null;
  function openDetail(cp, opts = {}) {
    const prev = S.sel;
    S.sel = cp;
    if (prev) refreshIcon(prev);
    refreshIcon(cp);
    const el = $('#detail');
    el.classList.remove('hidden');
    $('.detail-scroll', el).scrollTop = 0;
    setHash('#cp=' + encodeURIComponent(cp.id));
    if (opts.fly) {
      const m = markerFor(cp);
      if (cluster.hasLayer(m)) cluster.zoomToShowLayer(m, () => {});
      else map.flyTo([cp.la, cp.lo], Math.max(map.getZoom(), 17), { duration: 0.8 });
    }
    renderDetail(cp);
  }
  function closeDetail() {
    $('#detail').classList.add('hidden');
    const prev = S.sel; S.sel = null;
    if (prev) refreshIcon(prev);
    setHash(location.pathname + location.search);
  }

  function renderDetail(cp) {
    const d = cp.d || {};
    const cur = curOf(cp);
    // badges
    const badges = [`<span class="badge src" style="background:${SRC[cp.src].color}">${esc(SRC[cp.src].label)}</span>`,
      `<span class="badge">${cp.c === 'SG' ? '🇸🇬 Singapore' : '🇲🇾 ' + esc(regionName(cp.reg) || 'Malaysia')}</span>`];
    if (d.ca) badges.push('<span class="badge">Central Area</span>');
    if (d.flag) badges.push('<span class="badge flag">Check rates</span>');
    if (cp.cust) badges.push('<span class="badge">Customers</span>');
    if (cp.pr) badges.push('<span class="badge">Park &amp; Ride</span>');
    $('#dBadges').innerHTML = badges.join('');
    $('#dName').textContent = cp.n;
    const meta = [];
    if (d.k) meta.push(d.k);
    else if (!cp.rich && cp.named) meta.push(cp.place ? 'Parking' : OSM_TYPE[cp.t] || (cp.src === 'moto' ? 'Motorcycle parking' : 'Car park'));
    if (!cp.rich && !cp.named) meta.push('Unnamed on OpenStreetMap');
    if (cp.cap) meta.push(cp.cap + ' lots');
    if (d.code) meta.push('Code ' + d.code);
    if (S.me) meta.push(fmtDist(dist(S.me.lat, S.me.lon, cp.la, cp.lo)) + ' away');
    $('#dMeta').textContent = meta.join(' · ');

    // now
    const ni = nowInfo(cp);
    $('#dNow').textContent = ni.txt;
    $('#dNowCard').classList.toggle('free', !!ni.free);
    let nowSub = '';
    if (ni.until != null && ni.until > 0 && ni.until < 1440) nowSub = `until ${fmtClock(new Date(Date.now() + ni.until * 6e4))}`;
    if (ni.cap) nowSub += (nowSub ? ' · ' : '') + `capped at ${money(ni.cap, cur)}`;
    if (ni.osm) nowSub = 'Marked free on OpenStreetMap';
    if (!nowSub && !cp.pf && cp.rich) nowSub = 'No estimate: see the rates below';
    $('#dNowSub').textContent = nowSub;

    // live lots
    const lv = d.code && S.live[d.code];
    $('#dLotsCard').classList.toggle('hidden', !(cp.src === 'hdb'));
    if (cp.src === 'hdb') {
      if (lv) {
        $('#dLots').textContent = `${lv.a} / ${lv.t}`;
        $('#dLotsBar').style.width = `${Math.max(3, Math.min(100, lv.a / lv.t * 100))}%`;
        $('#dLotsBar').style.background = liveColor(cp);
        $('#dLotsSub').textContent = lv.at ? `updated ${fmtClock(new Date(lv.at))}` : 'live';
      } else {
        $('#dLots').textContent = '—';
        $('#dLotsBar').style.width = '0';
        $('#dLotsSub').textContent = S.liveAt ? 'No live data for this car park' : 'Fetching live lots…';
      }
    }

    // navigation
    $('#goGoogle').href = `https://www.google.com/maps/dir/?api=1&destination=${cp.la},${cp.lo}&travelmode=driving`;
    $('#goWaze').href = `https://waze.com/ul?ll=${cp.la},${cp.lo}&navigate=yes`;
    $('#goApple').href = `https://maps.apple.com/?daddr=${cp.la},${cp.lo}&dirflg=d`;

    // calculator
    $('#calcCard').classList.toggle('hidden', !cp.pf);
    if (cp.pf) {
      $('#calcCur').textContent = cur === 'MYR' ? 'Ringgit (RM)' : 'Singapore dollars (S$)';
      const start = $('#cStart');
      if (!start.dataset.touched) start.value = toLocalInput(new Date());
      $('#cDur').value = S.dur;
      runCalc();
    }

    // park button
    const parkedHere = S.parked && S.parked.id === cp.id;
    $('#btnPark').classList.toggle('on', !!parkedHere);
    $('#btnPark').innerHTML = parkedHere ? '<span class="pulse-p sm">P</span> End parking session' : '<span class="pulse-p sm">P</span> I parked here, start the timer';

    // fav
    $('#btnFav').classList.toggle('on', S.favs.some(f => f.id === cp.id));

    renderRates(cp);
    renderInfo(cp);
    renderGuide(cp);
    renderSources(cp);
  }

  function toLocalInput(dt) {
    const p = n => String(n).padStart(2, '0');
    return `${dt.getFullYear()}-${p(dt.getMonth() + 1)}-${p(dt.getDate())}T${p(dt.getHours())}:${p(dt.getMinutes())}`;
  }
  function runCalc() {
    const cp = S.sel;
    if (!cp || !cp.pf) return;
    const mins = +$('#cDur').value;
    $('#cDurLbl').textContent = fmtDur(mins);
    const startV = $('#cStart').value;
    const start = startV ? new Date(startV) : new Date();
    const e = estimate(cp.pf, start, mins, S.ph);
    const out = $('#cCost');
    const notes = [];
    if (!e || e.cost == null) {
      out.textContent = 'No estimate for this day';
      out.classList.add('na');
      notes.push('This car park only publishes rates for some days. See the rates below.');
    } else {
      out.classList.remove('na');
      out.textContent = e.blocked >= mins ? 'Season parking only' : (e.cost === 0 ? 'FREE' : money(e.cost, e.cur));
      if (e.blocked >= mins) out.classList.add('na');
      if (e.blocked && e.blocked < mins) notes.push({ w: 1, t: `Short-term parking isn't allowed for ${fmtDur(e.blocked)} of this stay (reserved/season holders only).` });
      if (e.free) notes.push(`${fmtDur(e.free)} of it is free.`);
      if (e.unknown) notes.push({ w: 1, t: `No published rate for ${fmtDur(e.unknown)} of this stay, so that part isn't counted.` });
      if (e.capped) notes.push('Daily cap applied.');
      if (e.grace) notes.push(`Free: you leave within the ${P[cp.pf].grace}-minute grace period.`);
    }
    const end = new Date(start.getTime() + mins * 6e4);
    $('#cLeave').textContent = `leave ${end.toDateString() === start.toDateString() ? '' : end.toLocaleDateString('en-SG', { weekday: 'short' }) + ' '}${fmtClock(end)}${S.ph ? ' · PH rates' : ''}`;
    const d = cp.d || {};
    if (d.note) notes.push(d.note);
    if (cp.src === 'hdb' && d.sys && /electronic/i.test(d.sys)) notes.push('Electronic parking is charged by the minute.');
    $('#cNotes').innerHTML = notes.map(n => typeof n === 'string' ? `<li>${esc(n)}</li>` : `<li class="warn">${esc(n.t)}</li>`).join('');
  }

  function renderRates(cp) {
    const d = cp.d || {};
    const box = $('#dRates');
    let html = '', tag = '';
    const cur = curOf(cp);
    if (cp.src === 'jtc') {
      tag = `JTC, Jan 2025 · page ${d.pg}`;
      for (const [veh, txt] of Object.entries(d.rt || {})) html += `<div class="rate-block"><h4>${esc(veh)}</h4><pre>${esc(txt)}</pre></div>`;
      if (d.season) html += `<div class="rate-block"><h4>Season parking</h4><pre>${esc(d.season)}</pre></div>`;
    } else if (cp.src === 'hdb') {
      tag = 'HDB rules';
      const lines = [];
      if (/^no$/i.test(d.st)) lines.push('No short-term parking (season parking only).');
      else {
        lines.push(d.ca ? 'Cars: $1.20 per half hour Mon–Sat 7am–5pm; $0.60 per half hour at other times' : 'Cars: $0.60 per half hour');
        lines.push(`Day parking (7am–10.30pm) capped at ${d.ca ? '$20' : '$12'}`);
        lines.push(d.np ? `Night Parking Scheme: 10.30pm–7am capped at $5; a whole day (7am–7am) is capped at ${d.ca ? '$20' : '$12'}` : 'Not in the Night Parking Scheme (no $5 night cap)');
        if (/electronic/i.test(d.sys || '')) lines.push('Free if you leave within 15 minutes; charged by the minute after that');
        if (d.fp && !/^no$/i.test(d.fp)) lines.push(`Free parking: ${d.fp.replace(/Sun & Ph/i, 'Sundays & public holidays').replace(/Fr /i, 'from ')}`);
        lines.push(`Short-term parking hours: ${d.st}`);
      }
      html = `<ul class="rate-lines">${lines.map(l => `<li>${esc(l)}</li>`).join('')}</ul>`;
    } else if (d.rates) {
      tag = `checked ${D.curatedChecked}`;
      html = `<ul class="rate-lines">${d.rates.map(l => `<li>${esc(l)}</li>`).join('')}</ul>`;
      if (d.flag) html += `<p class="small" style="color:var(--warn);margin:6px 0 0">⚠️ ${esc(d.flag)}</p>`;
      if (d.lta) html += ltaHtml(d.lta, true);
    } else if (d.lta) {
      tag = 'LTA list · may be dated';
      html = ltaHtml(d.lta, false);
    } else {
      tag = 'OpenStreetMap';
      const lines = [];
      if (cp.feeText) lines.push(`Fee tag on OpenStreetMap: “${cp.feeText}”`);
      else if (cp.fee === 'n') lines.push('Marked as free on OpenStreetMap (not confirmed)');
      else if (cp.fee === 'y') lines.push('Marked as paid on OpenStreetMap, but no price listed');
      else lines.push('No price listed for this car park yet.');
      html = `<ul class="rate-lines">${lines.map(l => `<li>${esc(l)}</li>`).join('')}</ul>`;
    }
    $('#dRatesTag').textContent = tag;
    box.innerHTML = html || '<p class="muted">No rates published.</p>';
    void cur;
  }

  // LTA OneMotoring car park rates (data.gov.sg). Free text, shown as published.
  const LTA_COLS = [['w1', 'Weekdays'], ['w2', 'Weekdays (later)'], ['sa', 'Saturday'], ['su', 'Sunday & PH']];
  function ltaHtml(list, secondary) {
    let h = secondary ? '<h4 class="lta-h">Also listed by LTA (older data)</h4>' : '';
    for (const rec of list) {
      rec.rows.forEach((row, i) => {
        const lines = [];
        for (const [k, label] of LTA_COLS) {
          if (!row[k]) continue;
          const same = /^same as/i.test(row[k]);
          lines.push(`<li><b>${label}:</b> ${esc(same ? row[k].replace(/wkdays?/i, 'weekdays') : row[k])}</li>`);
        }
        if (rec.rows.length > 1) h += `<p class="small muted" style="margin:6px 0 2px">Rate set ${i + 1} of ${rec.rows.length}</p>`;
        h += `<ul class="rate-lines">${lines.join('')}</ul>`;
      });
    }
    h += '<p class="small" style="color:var(--warn);margin:6px 0 0">⚠️ From LTA’s car park rates list on data.gov.sg. Many entries are several years old '
      + '(some still show pre-2023 GST prices like $1.07), so check the signs at the entrance.</p>';
    return h;
  }

  function renderInfo(cp) {
    const d = cp.d || {};
    const rows = [];
    if (d.op || cp.op) rows.push(['Operator', d.op || cp.op]);
    if (d.k) rows.push(['Type', d.k]);
    if (d.sys) rows.push(['Payment', d.sys]);
    if (d.dk) rows.push(['Decks', d.dk]);
    if (d.gh) rows.push(['Gantry height', d.gh + ' m']);
    if (d.bs) rows.push(['Basement', 'Yes']);
    if (cp.cap) rows.push(['Capacity', cp.cap + ' lots']);
    if (cp.cust) rows.push(['Access', 'Customers only']);
    if (d.lp === 'street') rows.push(['Map pin', 'Approximate (street / estate level)']);
    if (d.lp === 'manual') rows.push(['Map pin', 'Approximate']);
    if (d.area) rows.push(['LTA area', d.area]);
    rows.push(['Coordinates', `${cp.la.toFixed(5)}, ${cp.lo.toFixed(5)}`]);
    $('#dInfo').innerHTML = rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('');
  }

  function guideFor(cp) {
    const r = cp.c === 'SG' ? 'Singapore' : regionName(cp.reg);
    return D.guides[r] || null;
  }
  function renderGuide(cp) {
    const g = !cp.rich || cp.src === 'mall' && cp.c === 'MY' ? guideFor(cp) : null;
    $('#dGuideCard').classList.toggle('hidden', !g);
    if (!g) return;
    $('#dGuideTitle').textContent = g.title;
    $('#dGuide').innerHTML = g.lines.map(l => `<li>${esc(l)}</li>`).join('')
      + g.sources.map(([t, u]) => `<li><a href="${esc(u)}" target="_blank" rel="noopener">${esc(t)}</a></li>`).join('');
  }

  function renderSources(cp) {
    const d = cp.d || {};
    const L2 = [];
    const link = (t, u) => L2.push(`<li><a href="${esc(u)}" target="_blank" rel="noopener">${esc(t)}</a></li>`);
    if (cp.src === 'hdb') {
      link('HDB Carpark Information (data.gov.sg)', GOV.hdbInfo);
      link('HDB short-term parking charges', GOV.hdbRates);
      link('Live lots: data.gov.sg carpark availability API', 'https://data.gov.sg/datasets/d_ca933a644e55d34fe21f28b8052fac63/view');
    } else if (cp.src === 'jtc') {
      link(`JTC carpark details, Jan 2025 (PDF, page ${d.pg})`, GOV.jtcPdf);
      L2.push('<li>Map pin placed from OpenStreetMap / Overture address points</li>');
    } else if (cp.rich) {
      (d.srcs || []).forEach(([t, u]) => link(t, u));
      if (d.lta) {
        link('LTA OneMotoring car park rates (data.gov.sg)', GOV.lta);
        if (!d.srcs) L2.push('<li>Map pin placed from OpenStreetMap / Overture address and places data</li>');
      }
    } else {
      link('OpenStreetMap (view this spot)', `https://www.openstreetmap.org/?mlat=${cp.la}&mlon=${cp.lo}#map=19/${cp.la}/${cp.lo}`);
      if (cp.place) L2.push('<li>Overture Maps places data</li>');
      else L2.push(`<li>Overture Maps ${esc(D.overture)} release (OpenStreetMap data, ODbL)</li>`);
    }
    $('#dSources').innerHTML = L2.join('');
  }

  // ------------------------------------------------------------------ live HDB lots (data.gov.sg)
  async function fetchLive() {
    if (!CP.some(cp => cp.src === 'hdb')) return;
    try {
      const r = await fetch(GOV.hdbLive, { cache: 'no-store' });
      if (!r.ok) throw new Error(r.status);
      const j = await r.json();
      const live = {};
      for (const c of (j.items && j.items[0] && j.items[0].carpark_data) || []) {
        let a = 0, t = 0, has = false;
        for (const inf of c.carpark_info || []) {
          if (inf.lot_type === 'C') { a += +inf.lots_available || 0; t += +inf.total_lots || 0; has = true; }
        }
        if (!has || !t) continue;
        const prev = live[c.carpark_number];
        const at = Date.parse(c.update_datetime + '+08:00') || null;
        if (!prev || (at && at > (prev.at || 0))) live[c.carpark_number] = { a: Math.min(a, t), t, at };
      }
      S.live = live;
      S.liveAt = Date.now();
      for (const cp of CP) if (cp.src === 'hdb' && markers[cp.i]) refreshIcon(cp);
      renderList();
      if (S.sel && S.sel.src === 'hdb') renderDetail(S.sel);
    } catch (err) {
      S.liveAt = S.liveAt || 0;
      console.info('Live lots unavailable here (no internet access?)', err && err.message);
    }
  }

  // ------------------------------------------------------------------ location
  let meMarker = null, accCircle = null;
  function startWatch(fromUser) {
    if (!('geolocation' in navigator)) { toast('Location is not available on this device'); return; }
    if (S.watchId != null) return;
    S.follow = !!fromUser;
    updateLocBtn();
    S.watchId = navigator.geolocation.watchPosition(onPos, onPosErr, { enableHighAccuracy: true, maximumAge: 5000, timeout: 20000 });
  }
  function stopWatch() {
    if (S.watchId != null) navigator.geolocation.clearWatch(S.watchId);
    S.watchId = null; S.me = null; S.follow = false;
    if (meMarker) { map.removeLayer(meMarker); map.removeLayer(accCircle); meMarker = accCircle = null; }
    updateLocBtn();
    renderList();
  }
  let firstFix = true;
  function onPos(p) {
    const { latitude: lat, longitude: lon, accuracy, heading, speed } = p.coords;
    S.me = { lat, lon, acc: accuracy, heading: speed > 0.7 && heading != null && !isNaN(heading) ? heading : null };
    store.set('locOK', true);
    $('#locPrompt').classList.add('hidden');
    if (!meMarker) {
      meMarker = L.marker([lat, lon], { icon: L.divIcon({ className: '', html: '<div class="me"><span class="cone"></span><i></i></div>', iconSize: [22, 22] }), zIndexOffset: 1000, keyboard: false, interactive: false }).addTo(map);
      accCircle = L.circle([lat, lon], { radius: accuracy, color: '#3d8bff', weight: 1, opacity: 0.4, fillOpacity: 0.08, interactive: false }).addTo(map);
    } else {
      meMarker.setLatLng([lat, lon]);
      accCircle.setLatLng([lat, lon]).setRadius(accuracy);
    }
    const el = meMarker.getElement() && meMarker.getElement().querySelector('.me');
    if (el) {
      el.classList.toggle('heading', S.me.heading != null);
      if (S.me.heading != null) el.querySelector('.cone').style.transform = `rotate(${S.me.heading}deg)`;
    }
    if (S.follow) {
      if (firstFix) map.flyTo([lat, lon], Math.max(map.getZoom(), 16), { duration: 1 });
      else map.panTo([lat, lon], { animate: true });
    }
    firstFix = false;
    renderListSoon();
  }
  function onPosErr(e) {
    if (e.code === 1) {
      toast('Location permission denied. Turn it on in your browser settings to see car parks near you.');
      store.set('locOK', false);
      stopWatch();
    } else if (!S.me) toast('Still looking for your location…');
  }
  function updateLocBtn() {
    const b = $('#btnLocate');
    b.classList.toggle('active', S.watchId != null);
    b.classList.toggle('follow', S.follow);
    $('use', b).setAttribute('href', S.follow ? '#i-follow' : '#i-locate');
    b.setAttribute('aria-label', S.follow ? 'Stop following my location' : 'Show my location');
  }

  // ------------------------------------------------------------------ parking timer
  let carMarker = null;
  function renderParked() {
    const p = S.parked;
    $('#parked').classList.toggle('hidden', !p);
    if (carMarker) { map.removeLayer(carMarker); carMarker = null; }
    if (!p) return;
    carMarker = L.marker([p.la, p.lo], { icon: L.divIcon({ className: '', html: '<div class="car-pin">🚗</div>', iconSize: [30, 30], iconAnchor: [15, 26] }), zIndexOffset: 900, title: 'Your car' }).addTo(map);
    carMarker.on('click', () => { const cp = byId.get(p.id); if (cp) openDetail(cp); });
    tickParked();
  }
  function tickParked() {
    const p = S.parked;
    if (!p) return;
    const mins = Math.max(1, Math.round((Date.now() - p.t0) / 6e4));
    $('#parkedName').textContent = p.n;
    $('#parkedTime').textContent = fmtDur(mins);
    const e = p.pf ? estimate(p.pf, new Date(p.t0), mins, false) : null;
    $('#parkedCost').textContent = e && e.cost != null ? `~${e.cost === 0 ? 'free so far' : money(e.cost, e.cur) + ' so far'}` : 'no estimate';
  }
  function togglePark(cp) {
    if (S.parked && S.parked.id === cp.id) return endPark();
    S.parked = { id: cp.id, n: cp.n, la: cp.la, lo: cp.lo, pf: cp.pf || null, t0: Date.now() };
    store.set('parked', S.parked);
    renderParked();
    renderDetail(cp);
    toast('Timer started. We\'ll remember where you parked 🚗');
  }
  function endPark() {
    const p = S.parked;
    if (!p) return;
    const mins = Math.max(1, Math.round((Date.now() - p.t0) / 6e4));
    const e = p.pf ? estimate(p.pf, new Date(p.t0), mins, false) : null;
    S.parked = null;
    store.del('parked');
    renderParked();
    if (S.sel) renderDetail(S.sel);
    toast(`Parked ${fmtDur(mins)}${e && e.cost != null ? ` · about ${money(e.cost, e.cur)}` : ''}`);
  }

  // ------------------------------------------------------------------ search
  let searchIdx = null;
  function buildSearch() {
    searchIdx = CP.map(cp => (cp.rich || cp.named ? cp.n.toLowerCase() : '') + (cp.d && cp.d.code ? ' ' + cp.d.code.toLowerCase() : ''));
  }
  function doSearch(q) {
    const box = $('#results');
    q = q.trim().toLowerCase();
    $('#btnClear').classList.toggle('hidden', !q);
    if (q.length < 2) { box.classList.add('hidden'); return; }
    if (!searchIdx) buildSearch();
    const words = q.split(/\s+/);
    const c = map.getCenter();
    const hits = [];
    for (let i = 0; i < CP.length; i++) {
      const s = searchIdx[i];
      if (!s || !words.every(w => s.includes(w))) continue;
      const cp = CP[i];
      let score = s.startsWith(q) ? 3 : s.includes(' ' + words[0]) ? 2 : 1;
      if (cp.rich) score += 1.5;
      if (cp.d && cp.d.code && cp.d.code.toLowerCase() === q) score += 5;
      hits.push([score, dist(c.lat, c.lng, cp.la, cp.lo), cp]);
    }
    hits.sort((a, b) => b[0] - a[0] || a[1] - b[1]);
    // regions (states) as quick jumps
    const regs = D.regions.map((r, i) => [r, i]).filter(([r]) => r.toLowerCase().includes(q)).slice(0, 3);
    const html = regs.map(([r, i]) => `<button data-reg="${i}"><span class="dot osm"></span><span><div class="r-name">${esc(r)}</div><div class="r-sub">Go to area</div></span></button>`).join('')
      + hits.slice(0, 12).map(([, dd, cp]) => `<button data-i="${cp.i}"><span class="dot" style="background:${SRC[cp.src].color}"></span><span><div class="r-name">${esc(cp.n)}</div><div class="r-sub">${esc(cp.src === 'mall' && cp.d.k ? cp.d.k : SRC[cp.src].label)} · ${cp.c === 'SG' ? 'Singapore' : esc(regionName(cp.reg))} · ${fmtDist(dd)}</div></span></button>`).join('');
    box.innerHTML = html || `<div class="empty">No car parks called “${esc(q)}”. Try a mall, road or HDB code.</div>`;
    box.classList.remove('hidden');
  }

  // ------------------------------------------------------------------ misc UI
  let toastT;
  function toast(msg) {
    const t = $('#toast');
    t.textContent = msg;
    t.classList.add('show');
    clearTimeout(toastT);
    toastT = setTimeout(() => t.classList.remove('show'), 3200);
  }
  let rlT;
  function renderListSoon() { clearTimeout(rlT); rlT = setTimeout(renderList, 200); }
  function setSheet(open) {
    $('#sheet').classList.toggle('open', open);
    if (window.innerWidth < 900) $('.fabs').style.bottom = open ? 'calc(78dvh + 12px)' : '';
  }

  function aboutStats() {
    const cnt = k => CP.filter(cp => cp.src === k).length;
    const sg = CP.filter(cp => cp.c === 'SG').length, my = CP.length - sg;
    $('#aboutStats').innerHTML = `${CP.length.toLocaleString()} car parks: ${sg.toLocaleString()} in Singapore, ${my.toLocaleString()} in Malaysia.<br>
      HDB ${cnt('hdb').toLocaleString()} · JTC ${cnt('jtc')} · malls, buildings &amp; attractions ${cnt('mall')} · street ${cnt('street').toLocaleString()} · motorcycle ${cnt('moto').toLocaleString()} · other ${cnt('osm').toLocaleString()}`;
    const src = [
      ['JTC carpark details (Jan 2025 PDF): rates, season rates and operators', GOV.jtcPdf],
      ['HDB Carpark Information and live carpark availability (data.gov.sg)', GOV.hdbInfo],
      ['HDB short-term parking charges', GOV.hdbRates],
      ['OpenStreetMap contributors (ODbL), via Overture Maps ' + D.overture, 'https://overturemaps.org'],
      ['Mall and council rates: parking.com.my, rates.my, Motorist.my, MissLobang, Penang Talk and others (each linked on its car park)', 'https://parking.com.my/'],
      ['Map tiles © CARTO, © OpenStreetMap contributors', 'https://carto.com/attributions'],
    ];
    if (D.ltaCount) src.splice(2, 0, [`LTA OneMotoring car park rates (data.gov.sg): ${D.ltaCount} buildings, hotels and attractions, some years old`, GOV.lta]);
    $('#aboutSources').innerHTML = src.map(([t, u]) => `<li><a href="${esc(u)}" target="_blank" rel="noopener">${esc(t)}</a></li>`).join('');
    $('#aboutBuilt').textContent = `Data built ${D.built}. Hand-checked rates last checked ${D.curatedChecked}.`;
  }

  // ------------------------------------------------------------------ events
  $('#chips').addEventListener('click', e => {
    const b = e.target.closest('.chip');
    if (!b) return;
    const k = b.dataset.f;
    S.f[k] = !S.f[k];
    if ((k === 'SG' || k === 'MY') && !S.f.SG && !S.f.MY) S.f[k === 'SG' ? 'MY' : 'SG'] = true;
    syncChips();
    applyFilters();
  });
  function syncChips() {
    $$('#chips .chip').forEach(b => { const on = !!S.f[b.dataset.f]; b.classList.toggle('on', on); b.setAttribute('aria-pressed', on); });
  }
  $('.seg').addEventListener('click', e => {
    const b = e.target.closest('button');
    if (!b) return;
    S.sort = b.dataset.sort;
    $$('.seg button').forEach(x => { x.classList.toggle('on', x === b); x.setAttribute('aria-checked', x === b); });
    listLimit = 40;
    renderList();
  });
  $('#dur').value = String(S.dur);
  $('#dur').addEventListener('change', e => { S.dur = +e.target.value; store.set('dur', S.dur); renderList(); });
  $('#ph').addEventListener('change', e => { S.ph = e.target.checked; renderList(); if (S.sel) renderDetail(S.sel); if (S.f.free) applyFilters(); });
  $$('.tab').forEach(t => t.addEventListener('click', () => {
    S.tab = t.dataset.tab;
    $$('.tab').forEach(x => { x.classList.toggle('on', x === t); x.setAttribute('aria-selected', x === t); });
    $('#listControls').classList.toggle('hidden', S.tab === 'saved');
    renderList();
    setSheet(true);
  }));
  $('#list').addEventListener('click', e => {
    const st = e.target.closest('[data-stale]');
    if (st) { S.favs = S.favs.filter(f => f.id !== st.dataset.stale); store.set('favs', S.favs); renderList(); return; }
    const li = e.target.closest('.item');
    if (li) openDetail(CP[+li.dataset.i], { fly: true });
  });
  $('#list').addEventListener('keydown', e => {
    if (e.key === 'Enter' && e.target.classList.contains('item')) openDetail(CP[+e.target.dataset.i], { fly: true });
  });

  // sheet handle: tap or swipe
  const handle = $('#sheetHandle');
  let y0 = null;
  handle.addEventListener('click', () => setSheet(!$('#sheet').classList.contains('open')));
  $('.sheet-head').addEventListener('touchstart', e => { y0 = e.touches[0].clientY; }, { passive: true });
  handle.addEventListener('touchstart', e => { y0 = e.touches[0].clientY; }, { passive: true });
  document.addEventListener('touchend', e => {
    if (y0 == null) return;
    const dy = e.changedTouches[0].clientY - y0;
    y0 = null;
    if (dy < -30) setSheet(true);
    else if (dy > 30) setSheet(false);
  });

  // search
  let sT;
  $('#q').addEventListener('input', e => { clearTimeout(sT); sT = setTimeout(() => doSearch(e.target.value), 120); });
  $('#q').addEventListener('focus', e => { if (e.target.value) doSearch(e.target.value); });
  $('#q').addEventListener('keydown', e => {
    if (e.key === 'Enter') { const first = $('#results button'); if (first) first.click(); }
    if (e.key === 'Escape') { e.target.value = ''; doSearch(''); e.target.blur(); }
  });
  $('#btnClear').addEventListener('click', () => { $('#q').value = ''; doSearch(''); $('#q').focus(); });
  $('#results').addEventListener('click', e => {
    const b = e.target.closest('button');
    if (!b) return;
    $('#results').classList.add('hidden');
    $('#q').blur();
    if (b.dataset.reg != null) {
      const ri = +b.dataset.reg;
      const pts = CP.filter(cp => (ri === 0 ? cp.c === 'SG' : cp.c === 'MY' && cp.reg === ri)).map(cp => [cp.la, cp.lo]);
      if (pts.length) map.flyToBounds(L.latLngBounds(pts), { padding: [40, 40], duration: 1 });
      S.follow = false; updateLocBtn();
      return;
    }
    S.follow = false; updateLocBtn();
    openDetail(CP[+b.dataset.i], { fly: true });
  });
  document.addEventListener('click', e => { if (!e.target.closest('.searchbar, #results')) $('#results').classList.add('hidden'); });

  // buttons
  $('#btnLocate').addEventListener('click', () => {
    if (S.watchId == null) { startWatch(true); firstFix = true; return; }
    if (S.follow) { S.follow = false; updateLocBtn(); return; }
    S.follow = true; updateLocBtn();
    if (S.me) map.flyTo([S.me.lat, S.me.lon], Math.max(map.getZoom(), 16), { duration: 0.8 });
  });
  $('#btnAllowLoc').addEventListener('click', () => { firstFix = true; startWatch(true); });
  $('#btnTheme').addEventListener('click', () => { S.theme = S.theme === 'dark' ? 'light' : 'dark'; store.set('theme', S.theme); applyTheme(); });
  $('#btnMenu').addEventListener('click', () => { aboutStats(); $('#about').showModal(); });
  $('#btnResetLoc').addEventListener('click', () => { stopWatch(); store.set('locOK', false); toast('Location turned off'); });
  $('#btnBack').addEventListener('click', closeDetail);
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#detail').classList.contains('hidden')) closeDetail(); });
  $('#btnFav').addEventListener('click', () => {
    const cp = S.sel; if (!cp) return;
    const on = S.favs.some(f => f.id === cp.id);
    S.favs = on ? S.favs.filter(f => f.id !== cp.id) : [{ id: cp.id, n: cp.n, la: cp.la, lo: cp.lo }, ...S.favs];
    store.set('favs', S.favs);
    $('#btnFav').classList.toggle('on', !on);
    $('#savedCount').textContent = S.favs.length || '';
    toast(on ? 'Removed from saved' : 'Saved ⭐');
    if (S.tab === 'saved') renderList();
  });
  $('#btnShare').addEventListener('click', async () => {
    const cp = S.sel; if (!cp) return;
    const url = location.href.split('#')[0] + '#cp=' + encodeURIComponent(cp.id);
    const text = `${cp.n}: ${nowInfo(cp).txt}`;
    try {
      if (navigator.share) await navigator.share({ title: cp.n, text, url });
      else { await navigator.clipboard.writeText(`${text}\n${url}`); toast('Link copied'); }
    } catch { /* cancelled */ }
  });
  $('#btnPark').addEventListener('click', () => S.sel && togglePark(S.sel));
  $('#btnEndPark').addEventListener('click', endPark);
  $('#btnFindCar').addEventListener('click', () => {
    const p = S.parked; if (!p) return;
    S.follow = false; updateLocBtn();
    map.flyTo([p.la, p.lo], 18, { duration: 0.9 });
    const url = `https://www.google.com/maps/dir/?api=1&destination=${p.la},${p.lo}&travelmode=walking`;
    toast('Your car is here 🚗');
    const cp = byId.get(p.id);
    if (cp) openDetail(cp);
    else window.open(url, '_blank', 'noopener');
  });
  $('#cDur').addEventListener('input', () => { clearTimeout(calcTimer); calcTimer = setTimeout(runCalc, 30); });
  $('#cStart').addEventListener('input', e => { e.target.dataset.touched = '1'; runCalc(); });

  map.on('dragstart', () => { if (S.follow) { S.follow = false; updateLocBtn(); } });
  map.on('moveend', () => {
    const c = map.getCenter();
    store.set('view', [+c.lat.toFixed(5), +c.lng.toFixed(5), map.getZoom()]);
    renderListSoon();
  });
  map.on('click', () => { if (window.innerWidth < 900) setSheet(false); });

  // ------------------------------------------------------------------ start
  applyTheme();
  syncChips();
  $('#savedCount').textContent = S.favs.length || '';
  applyFilters();
  renderParked();
  setInterval(tickParked, 30000);

  // location: resume automatically if the user allowed it before, otherwise invite them
  (async () => {
    let state = null;
    try { state = (await navigator.permissions.query({ name: 'geolocation' })).state; } catch { /* Safari < 16 */ }
    if (state === 'granted' || (state == null && store.get('locOK', false))) { firstFix = !lastView; startWatch(!lastView); }
    else if (state !== 'denied') $('#locPrompt').classList.remove('hidden');
  })();

  // deep link #cp=<id> (on load, and when a shared link is opened in a tab that's already running)
  function openFromHash() {
    const m = location.hash.match(/cp=([^&]+)/);
    const cp = m && byId.get(decodeURIComponent(m[1]));
    if (cp && cp !== S.sel) openDetail(cp, { fly: true });
  }
  setTimeout(openFromHash, 300);
  window.addEventListener('hashchange', openFromHash);

  fetchLive();
  setInterval(() => { if (!document.hidden) fetchLive(); }, 120000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && Date.now() - (S.liveAt || 0) > 90000) fetchLive(); });

  if ('serviceWorker' in navigator && location.protocol === 'https:') {
    navigator.serviceWorker.register('sw.js').catch(() => {});
  }

  // for tests / debugging in the console
  window.ParkKaki = { estimate, nowInfo, CP, S, P };
})();
