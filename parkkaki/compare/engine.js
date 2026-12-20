/* ParkKaki rate engine: works out what a stay costs from a rate profile.
   Shared by the comparison page (inlined by tools/build_compare.py) and its tests (node).

   Profile kinds
   - sched: {cur, kind:'sched', sched:[{d:[days], segs:[seg…]}], cycle?:{s,c}, grace?}
       days: 1=Mon … 7=Sun, 8=public holiday. Later entries for a day override earlier ones.
       seg:  {f, t} minutes from midnight (f > t wraps past midnight, f === t is all day) and
             k:'r' rate p per u minutes (m:1 = charged by the minute)
             k:'t' tiered: steps [{n?, m, p}] = n blocks of m minutes at p, the last step repeats
             k:'e' p per entry      k:'f' free      k:'x' no short-term parking
             c: cap for that stretch (shared by segments with the same cg)
       cycle: cap for every 24 h starting at minute s.  grace: minutes that are free if you leave by then.
   - tier: {cur, kind:'tier', sched:[{d:[days], steps:[{n,m,p}], cap?}]} (rate by length of stay only) */
(function (root) {
  'use strict';
  const wdOf = date => (date.getDay() || 7);

  function pickSched(pf, code) {
    let s = null;
    for (const e of pf.sched) if (e.d.includes(code)) s = e;
    if (!s && code === 8) for (const e of pf.sched) if (e.d.includes(7)) s = e;
    return s;
  }

  // The segment in force at minute `mod` of a day; a segment that started yesterday and wraps wins.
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

  /** Cost of parking `mins` minutes from `start` (a Date). ph = the start day is a public holiday. */
  function estimate(pf, start, mins, ph) {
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
    const blocks = {}, caps = {}, cyc = {}, tiers = {}, alias = {};
    let total = 0, prevS = null, prevBk = null;
    for (let i = 0; i < mins; i++) {
      const abs = m0 + i, off = Math.floor(abs / 1440), mod = abs - off * 1440;
      const hit = segAt(pf, code(off), code(off - 1), mod);
      if (!hit) { res.unknown++; continue; }
      const s = hit.s, anchor = off + hit.a;
      let bk = anchor + ':' + hit.k;
      const ck = anchor + ':' + (s.cg || hit.k);
      // Crossing into a stretch with the very same rate (e.g. Sunday's $1.10/h running into Monday's
      // after-midnight $1.10/h) is one continuous charge, not a fresh block.
      if (alias[bk]) bk = alias[bk];
      else if (prevS && bk !== prevBk && !(bk in blocks) && s.k === 'r' && prevS.k === 'r' &&
               s.p === prevS.p && s.u === prevS.u && !!s.m === !!prevS.m) bk = alias[bk] = prevBk;
      prevS = s; prevBk = bk;
      const n = blocks[bk] = (blocks[bk] || 0) + 1;
      let addc = 0;
      if (s.k === 'r') addc = s.m ? s.p / s.u : ((n - 1) % s.u === 0 ? s.p : 0);
      else if (s.k === 't') {
        let st = tiers[bk];
        if (!st) st = tiers[bk] = { si: 0, left: s.steps[0].n ?? Infinity, next: 1 };
        if (n === st.next) {
          const step = s.steps[st.si];
          addc = step.p;
          st.next += step.m;
          if (--st.left <= 0 && st.si < s.steps.length - 1) { st.si++; st.left = s.steps[st.si].n ?? Infinity; }
        }
      } else if (s.k === 'e') addc = n === 1 ? s.p : 0;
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

  /** The rule in force at `date`, as a short label: "$0.60 / 30 min", "$2.20 per entry", "Free". */
  function rateAt(pf, date, ph, fmt) {
    if (!pf) return null;
    if (pf.kind === 'tier') {
      const s = pickSched(pf, ph ? 8 : wdOf(date));
      if (!s) return null;
      const a = s.steps[0], b = s.steps[1];
      return b ? `${fmt(a.p)} first ${dur(a.m * (a.n || 1))}, then ${fmt(b.p)} / ${dur(b.m)}` : `${fmt(a.p)} / ${dur(a.m)}`;
    }
    const mod = date.getHours() * 60 + date.getMinutes();
    const wd = ph ? 8 : wdOf(date);
    const hit = segAt(pf, wd, wdOf(date) === 1 ? 7 : wdOf(date) - 1, mod);
    if (!hit) return null;
    const s = hit.s;
    if (s.k === 'f') return 'Free';
    if (s.k === 'x') return 'No short-term parking';
    if (s.k === 'e') return `${fmt(s.p)} per entry`;
    if (s.k === 'r') return `${fmt(s.p)} / ${dur(s.u)}${s.m && s.u > 1 ? ' (by the minute)' : ''}`;
    if (s.k === 't') {
      const a = s.steps[0], b = s.steps[1];
      return b ? `${fmt(a.p)} first ${dur(a.m * (a.n || 1))}, then ${fmt(b.p)} / ${dur(b.m)}` : `${fmt(a.p)} / ${dur(a.m)}`;
    }
    return null;
  }
  const dur = m => m === 1 ? 'min' : m < 60 ? `${m} min` : m % 60 ? `${(m / 60).toFixed(1)} h` : m === 60 ? 'h' : `${m / 60} h`;

  root.PKEngine = { estimate, rateAt, segAt, pickSched };
})(typeof window !== 'undefined' ? window : globalThis);
