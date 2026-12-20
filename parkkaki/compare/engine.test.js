// Hand-checked cases for compare/engine.js.  Run: node parkkaki/compare/engine.test.js
'use strict';
require('./engine.js');
const { estimate, rateAt } = globalThis.PKEngine;

// Profiles as tools/build_compare.py writes them (Suntec/Raffles come from lta_parse.py's reading of the LTA text).
const SUNTEC = { cur: 'SGD', kind: 'sched', sched: [
  { d: [1, 2, 3, 4, 5], segs: [
    { k: 't', steps: [{ n: 1, m: 60, p: 2.2 }, { m: 30, p: 1.1 }], f: 420, t: 1020 },   // 7am-5pm $2.20 1st h, $1.10 / 30 min
    { k: 'e', p: 2.2, f: 1020, t: 0 },                                                  // 5pm-12am $2.20 per entry
    { k: 'r', p: 1.1, u: 60, f: 0, t: 420 }] },                                         // after 12am $1.10 / h
  { d: [6, 7, 8], segs: [{ k: 'r', p: 1.1, u: 60, f: 0, t: 0 }] }] };                   // weekends/PH $1.10 / h
const RAFFLES = { cur: 'SGD', kind: 'sched', sched: [
  { d: [1, 2, 3, 4, 5, 6], segs: [
    { k: 't', steps: [{ n: 1, m: 30, p: 3 }, { m: 30, p: 1.5 }], f: 0, t: 1080 },
    { k: 'e', p: 6, f: 1080, t: 0 }] },
  { d: [7, 8], segs: [{ k: 'e', p: 6, f: 0, t: 0 }] }] };
const HDB_CENTRAL = { cur: 'SGD', kind: 'sched', grace: 15, sched: [          // central area, no night parking
  { d: [1, 2, 3, 4, 5, 6], segs: [
    { k: 'r', p: 1.2, u: 30, f: 420, t: 1020, m: 1, cg: 'day', c: 20 },
    { k: 'r', p: 0.6, u: 30, f: 1020, t: 1350, m: 1, cg: 'day', c: 20 },
    { k: 'r', p: 0.6, u: 30, f: 1350, t: 420, m: 1 },
    { k: 'x', f: 1350, t: 420 }] },
  { d: [7, 8], segs: [
    { k: 'r', p: 0.6, u: 30, f: 420, t: 1350, m: 1, cg: 'day', c: 20 },
    { k: 'r', p: 0.6, u: 30, f: 1350, t: 420, m: 1 },
    { k: 'x', f: 1350, t: 420 }] }] };
const JTC_NIGHTCAP = { cur: 'SGD', kind: 'sched', sched: [
  { d: [1, 2, 3, 4, 5, 6], segs: [
    { k: 'r', p: 0.6, u: 30, m: 1, f: 420, t: 1350 },
    { k: 'r', p: 0.6, u: 30, m: 1, c: 5, f: 1350, t: 420 }] },
  { d: [7, 8], segs: [{ k: 'f', f: 0, t: 1440 }] }] };
const TIER = { cur: 'MYR', kind: 'tier', sched: [{ d: [1, 2, 3, 4, 5, 6, 7, 8], steps: [{ n: 1, m: 180, p: 4 }, { m: 60, p: 1 }], cap: 15 }] };

// 22 Dec 2026 is a Tuesday, 27 Dec 2026 a Sunday
const at = (d, h, m = 0) => new Date(2026, 11, d, h, m);
const cases = [
  ['Suntec Tue 3pm, 4 h: 2.20 + 1.10 + 1.10, then 2.20 entry after 5pm', SUNTEC, at(22, 15), 240, 6.6],
  ['Suntec Tue 10am, 3 h: 2.20 + 4 x 1.10', SUNTEC, at(22, 10), 180, 6.6],
  ['Suntec Sun 11:45pm, 2 h: one continuous $1.10/h across midnight', SUNTEC, at(27, 23, 45), 120, 2.2],
  ['Suntec Tue 3pm on a PH, 2 h: weekend rate', SUNTEC, at(22, 15), 120, 2.2, true],
  ['Raffles Hotel Mon 10am, 2 h: 3 + 3 x 1.50', RAFFLES, at(21, 10), 120, 7.5],
  ['Raffles Hotel Sun 2pm, 5 h: one entry', RAFFLES, at(27, 14), 300, 6],
  ['HDB central Tue 10am, 2 h at $1.20/30 min', HDB_CENTRAL, at(22, 10), 120, 4.8],
  ['HDB central Tue 4pm, 2 h: 1 h at $1.20/30 + 1 h at $0.60/30', HDB_CENTRAL, at(22, 16), 120, 3.6],
  ['HDB central Tue 7am, 12 h: hits the $20 day cap', HDB_CENTRAL, at(22, 7), 720, 20],
  ['HDB central 10 min: inside the 15-min grace', HDB_CENTRAL, at(22, 10), 10, 0],
  ['HDB central Sun 10am, 1 h at $0.60/30', HDB_CENTRAL, at(27, 10), 60, 1.2],
  ['JTC Mon 10:30pm, 8 h: night stretch capped at $5', JTC_NIGHTCAP, at(21, 22, 30), 480, 5],
  ['JTC Sun 10am, 3 h: free', JTC_NIGHTCAP, at(27, 10), 180, 0],
  ['Mall tier 2 h: first 3 h flat', TIER, at(22, 10), 120, 4],
  ['Mall tier 5 h: 4 + 2 x 1', TIER, at(22, 10), 300, 6],
  ['Mall tier 30 h: one day capped (15) + 6 h (4 + 3)', TIER, at(22, 10), 1800, 22],
];

let bad = 0;
for (const [name, pf, start, mins, want, ph] of cases) {
  const r = estimate(pf, start, mins, !!ph);
  const ok = Math.abs(r.cost - want) < 0.005 && !r.partial;
  if (!ok) bad++;
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}: got ${r.cost}${ok ? '' : `, want ${want}`}${r.partial ? ' (partial)' : ''}`);
}
// no short-term parking at night in a car park without night parking
const night = estimate(HDB_CENTRAL, at(22, 22), 60);
const nightOk = night.blocked === 30;
if (!nightOk) bad++;
console.log(`${nightOk ? 'ok  ' : 'FAIL'} HDB central 10pm: last 30 min flagged as not allowed (blocked ${night.blocked} min)`);
const fmt = v => 'S$' + v.toFixed(2);
const lbl = rateAt(SUNTEC, at(22, 10), false, fmt);
const lblOk = lbl === 'S$2.20 first h, then S$1.10 / 30 min';
if (!lblOk) bad++;
console.log(`${lblOk ? 'ok  ' : 'FAIL'} rate label: ${lbl}`);
console.log(bad ? `${bad} failed` : 'all passed');
process.exit(bad ? 1 : 0);
