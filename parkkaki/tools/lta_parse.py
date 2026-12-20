#!/usr/bin/env python3
"""Turn LTA OneMotoring car park rate text into ParkKaki rate profiles (best effort).

LTA's list (data.gov.sg) is free text written by each operator, e.g.
    "7am-5pm: $2.20 for 1st hr; $1.10 for sub. ½ hr"   /   "5pm-12am:$2.20 per entry; Aft 12am:$1.10 per hr"
This module reads the common patterns into a 'sched' profile (see README, "Rate profiles").
Anything it can't read *completely* is rejected (returns None) so the app shows the text instead
of a wrong price. Used by build_compare.py; run it directly to see what parses:

    python3 lta_parse.py            # summary + every rejected car park and why
"""
import json, pathlib, re

WEEK, SAT, SUN = [1, 2, 3, 4, 5], [6], [7, 8]

MONEY = r'[Ss]?\$\s?(\d+(?:\.\d+)?)'
TIME = r'(?:\d{1,2}(?:[.:]\d{2})?\s*(?:am|pm)|12\s*midnight|midnight|12\s*noon|noon|\d{4}(?!\s*(?:hrs?|mins?)))'


def tmin(s, end=False):
    """'5.59pm' -> 1080 (rounded up), '8.01am' -> 480, '0700' -> 420, 'midnight' -> 0."""
    s = s.strip().lower().replace(' ', '')
    if 'midnight' in s:
        return 0
    if 'noon' in s:
        return 720
    m = re.fullmatch(r'(\d{4})', s)
    if m:
        h, mi = int(s[:2]), int(s[2:])
    else:
        m = re.fullmatch(r'(\d{1,2})(?:[.:](\d{2}))?(am|pm)', s)
        if not m:
            raise ValueError(s)
        h, mi = int(m.group(1)) % 12 + (12 if m.group(3) == 'pm' else 0), int(m.group(2) or 0)
    v = h * 60 + mi
    if mi == 59:
        v += 1          # "5.59pm" means until 6pm
    elif mi == 1:
        v -= 1          # "8.01am" means from 8am
    return v % 1440


def unit_min(s):
    """'hr' -> 60, '½ hr' -> 30, '30 mins' -> 30, '15mins' -> 15, 'min' -> 1, '2 hrs' -> 120."""
    s = s.strip().lower()
    if re.fullmatch(r'(?:½|half|1/2)\s*(?:an\s*)?(?:hr|hour)', s):
        return 30
    m = re.fullmatch(r'(\d+)?\s*(hrs?|hours?|mins?|minutes?)', s)
    if not m:
        return None
    n = int(m.group(1) or 1)
    return n * 60 if m.group(2).startswith('h') else n


UNIT = r'(?:(?:½|half|1/2)\s*(?:an\s*)?(?:hr|hour)|\d*\s*(?:hrs?|hours?|mins?|minutes?))'
DAYQ = [  # (regex at the start of a clause, days it covers)
    (r'(?:mon(?:day)?\s*(?:-|to)\s*thu(?:rs(?:day)?)?)', [1, 2, 3, 4]),
    (r'(?:mon(?:day)?\s*(?:-|to)\s*fri(?:day)?|weekdays?)', [1, 2, 3, 4, 5]),
    (r'(?:mon(?:day)?\s*(?:-|to)\s*sat(?:urday)?)', [1, 2, 3, 4, 5, 6]),
    (r'(?:fri(?:day)?\s*(?:/|&|and)\s*sat\s*(?:-|to)\s*sun\s*/\s*ph)', [5, 6, 7, 8]),
    (r'(?:fri(?:day)?\s*(?:-|to)\s*sun(?:day)?\s*(?:/|&|and)?\s*(?:ph)?)', [5, 6, 7, 8]),
    (r'(?:fri(?:day)?\s*(?:-|to)\s*sat(?:urday)?)', [5, 6]),
    (r'(?:fri(?:day)?\s*(?:&|/|and)?\s*(?:eve\s*of\s*ph)?)', [5]),
    (r'(?:sat(?:urday)?\s*(?:,|&|/|-)\s*sun(?:day)?\s*(?:/|&|,)?\s*(?:ph|public\s*holidays?)?)', [6, 7, 8]),
    (r'(?:sat(?:urday)?)', [6]),
    (r'(?:sun(?:day)?\s*(?:/|&|and)?\s*(?:ph|public\s*holidays?)?)', [7, 8]),
    (r'(?:daily|everyday|all\s*day|mon\s*-\s*sun)', None),
]


def parse_rate(text):
    """Rate expression (no window) -> segment dict without f/t, or raise ValueError."""
    t = text.strip().lower()
    t = re.sub(r'\s*\*.*$', '', t)                                   # "*Based on ..." footnotes
    t = re.sub(r'\((?![^)]*\$)[^)]*\)', ' ', t)                        # notes in brackets without a price
    t = re.sub(r'\bsubseqent\b', 'subsequent', t).replace('for for', 'for')
    t = re.sub(r'\bor part thereof\b|\(per minute charging\)|\(per min(?:ute)? basis\)|per min(?:ute)? charging', lambda m: ' PERMIN ' if 'min' in m.group(0) else ' ', t)
    permin = 'PERMIN' in t
    t = t.replace('PERMIN', ' ')
    cap = None
    m = re.search(r'[(.;,]?\s*\(?\s*(?:capped at|max(?:imum)?(?:\s*daily\s*charge)?\s*[:.]?(?:\s*of)?|max\s*/\s*day\s*:?|cap(?:ped)?)\s*' + MONEY
                  + r'(?:\s*(?:per|/|for|every)\s*(?:day|entry|24\s*hrs?))?\s*\)?', t)
    if m:
        cap = float(m.group(1))
        t = t[:m.start()] + t[m.end():]
    t = re.sub(r'\s+', ' ', t).strip(' ;,.:-')
    seg = None
    if re.fullmatch(r'free(?: parking)?(?: daily)?', t):
        seg = {'k': 'f'}
    elif re.fullmatch(MONEY + r'\s*(?:per|/|for each|each)\s*entry', t):
        seg = {'k': 'e', 'p': float(re.match(MONEY, t).group(1))}
    else:
        m = re.fullmatch(MONEY + r'\s*(?:per|/|for|every)\s*(' + UNIT + r')', t)
        if m and not re.search(r'1st|first|sub', t):
            seg = {'k': 'r', 'p': float(m.group(1)), 'u': unit_min(m.group(2))}
        else:
            seg = {'k': 't', 'steps': parse_steps(t)}
    if seg['k'] in ('r', 't') and permin:
        seg['m'] = 1
    if cap is not None:
        if seg['k'] not in ('r', 't'):
            raise ValueError('cap on ' + seg['k'])
        seg['c'] = cap
    if seg['k'] == 'r' and not seg['u']:
        raise ValueError('unit')
    return seg


def parse_steps(t):
    """'$2.20 for 1st 2hrs; $1.10 per ½ hr for sub. ½ hr' -> [{'n':1,'m':120,'p':2.2},{'m':30,'p':1.1}]."""
    parts = [p.strip() for p in re.split(r'\s*[;,]\s*|\s+(?:and|then)\s+(?=\$|s\$)', t) if p.strip()]
    steps = []
    for i, p in enumerate(parts):
        p = p.strip(' .')
        m = re.fullmatch(r'(?:(\d)(?:st|nd|rd|th))\s*(?:hr|hour)\s*(?:onwards)?\s*[:-]?\s*' + MONEY + r'(?:\s*(?:per|/|for|every)\s*(' + UNIT + r'))?', p)
        if m:   # "1st hr $1.07", "2nd hr $0.55 per ½ hr", "3rd hr onwards: $1 per ½ hr"
            k, price, unit = int(m.group(1)), float(m.group(2)), unit_min(m.group(3)) if m.group(3) else 60
            done = sum(st['n'] * st['m'] for st in steps if 'n' in st)
            if done != (k - 1) * 60 or not unit:
                raise ValueError('nth hour ' + p)
            if 'onwards' in p or i == len(parts) - 1 and 'onwards' in p:
                steps.append({'m': unit, 'p': price})
            else:
                steps.append({'n': 60 // unit, 'm': unit, 'p': price})
            continue
        m = re.fullmatch(r'(?:aft(?:er)?|thereafter after)\s*(\d+)\s*(?:hrs?|hours?)\s*[:-]?\s*' + MONEY + r'\s*(?:per|/|for|every)\s*(' + UNIT + r')', p)
        if m:   # "Aft 2hrs: $0.35 per 15 mins"
            done = sum(st['n'] * st['m'] for st in steps if 'n' in st)
            if done != int(m.group(1)) * 60 or not unit_min(m.group(3)):
                raise ValueError('after hours ' + p)
            steps.append({'m': unit_min(m.group(3)), 'p': float(m.group(2))})
            continue
        m = re.fullmatch(MONEY + r'\s*(?:per|/)\s*(' + UNIT + r')', p)
        if m and not steps and i + 1 < len(parts) and re.search(r'\bsub', parts[i + 1]):
            steps.append({'n': 1, 'm': unit_min(m.group(2)), 'p': float(m.group(1))})   # "$2.57 per hr; $1.28 for sub. ½hr"
            continue
        m = (re.fullmatch(MONEY + r'\s*for\s*(?:the\s*)?(?:1st|first)\s*(' + UNIT + r')', p)
             or re.fullmatch(r'(?:1st|first)\s*(' + UNIT + r')\s*[:-]?\s*' + MONEY, p))
        if m:
            g = m.groups()
            price, unit = (g[0], g[1]) if p.lstrip().startswith(('$', 's$')) else (g[1], g[0])
            steps.append({'n': 1, 'm': unit_min(unit), 'p': float(price)})
            continue
        m = re.fullmatch(r'(?:1st|first)\s*(' + UNIT + r')\s*[:-]?\s*free', p)
        if m:
            steps.append({'n': 1, 'm': unit_min(m.group(1)), 'p': 0.0})
            continue
        # "$1.10 for sub. ½ hr", "$0.32 every 15 mins", "$1.10 per ½ hr for sub. ½ hr", "$1.20 per hr for sub. 2hrs"
        m = re.fullmatch(MONEY + r'\s*(?:for|per|/|every)?\s*(?:each\s*|every\s*)?(?:sub(?:sequent|\.)?\s*)?(' + UNIT + r')'
                         r'(?:\s*(?:for|per)\s*(?:the\s*)?(?:every\s*)?sub(?:sequent|\.)?\s*(' + UNIT + r'))?'
                         r'(?:\s*(?:after|thereafter|onwards|after the first\s*\S+)?(?:\s*\d*\s*(?:hrs?|hours?))?(?:\s*of parking)?)?', p)
        if m and (steps or 'sub' in p or 'every' in p):
            unit = unit_min(m.group(2))
            if not unit:
                raise ValueError('unit ' + p)
            span = unit_min(m.group(3)) if m.group(3) else None
            step = {'m': unit, 'p': float(m.group(1))}
            if span and span > unit:        # "$1.20 per hr for sub. 2hrs" -> limited number of blocks
                step['n'] = span // unit
            steps.append(step)
            continue
        raise ValueError('step ' + p)
    if not steps:
        raise ValueError('steps ' + t)
    if len(steps) == 1 and 'n' in steps[0]:
        raise ValueError('only the first block is priced: ' + t)
    for s in steps[:-1]:            # every step but the last must be limited
        if 'n' not in s:
            raise ValueError('open step ' + t)
    if 'n' in steps[-1] and len(steps) > 1:
        raise ValueError('closed tail ' + t)  # e.g. "$2.14 for 1st 2hrs" alone: what happens after?
    return steps


WINDOW = re.compile(r'^\s*(?:(?:from|between)\s*)?(' + TIME + r')\s*(?:-|–|to|till|until)\s*(' + TIME + r')\s*[:\-]?\s*')
WINDOW_BARE12 = re.compile(r'^\s*12\s*-\s*(' + TIME + r')\s*[:\-]?\s*')   # Bedok Mall: "12-11.59pm" = all day
AFTER = re.compile(r'^\s*(?:(?:aft(?:er)?\.?|from)\s*(' + TIME + r')|(' + TIME + r')\s*onwards)\s*[:\-]?\s*')
BEFORE = re.compile(r'^\s*(?:before|bef\.?)\s*(' + TIME + r')\s*[:\-]?\s*')


def split_clauses(text):
    """Field text -> list of (days or None, [windows], rate text). A window is (f, t) or ('aft', f)."""
    t = text.strip()
    t = re.sub(r'\([^)]*(?:car\s*park at|carpark at|excluding|incl|including|entrance|via|lots?|season|note|valid|grace|free parking from|validation)[^)]*\)', ' ', t, flags=re.I)
    t = t.replace('–', '-').replace('—', '-')
    t = re.sub(r'\s+', ' ', t).strip()
    # new clause wherever a day qualifier, time window or "Aft X" starts after ; or . or ,
    t = re.sub(r'\bsat(?:urday)?\s*,\s*sun', 'Sat-Sun', t, flags=re.I)
    t = re.sub(r'/\s*per\b', '/', t, flags=re.I)
    t = re.sub(r'\s*\(?(?:of\s*)?(?:the\s*)?(?:fol+owing|next)\s*day\)?\s*', ' ', t, flags=re.I)

    def bare(m):  # "5-11.59pm" -> "5pm-11.59pm"; "12-11.59pm" -> "12am-11.59pm"
        h, end, ap = int(m.group(1)), m.group(2), m.group(3).lower()
        return ('12am' if h == 12 else '%d%s' % (h, ap)) + '-' + end
    t = re.sub(r'(?<![\d.:$])(\d{1,2})\s*-\s*(\d{1,2}(?:[.:]\d{2})?\s*(am|pm))', bare, t, flags=re.I)
    pieces = re.split(r'(?:;|\.(?=\s)|,)\s*(?=(?:' + '|'.join(p for p, _ in DAYQ) + r')\b|' + TIME + r'\s*(?:-|to|onwards)|aft(?:er)?\.?\s*' + TIME + r'|before\s*\d)', t, flags=re.I)
    clauses = []
    for piece in pieces:
        p = piece.strip(' ;.,')
        if not p:
            continue
        days = None
        lp = p.lower()
        for rx, d in DAYQ:
            m = re.match(r'(' + rx + r')\s*[:,]?\s*', lp)
            if m and (m.end() < len(lp)) and m.group(1).strip():
                rest = lp[m.end():]
                # only treat as a day qualifier if something rate-like or a window follows
                if re.match(r'\(|' + TIME + r'|\$|s\$|1st|aft|free|\d', rest.strip()):
                    days = d if d is not None else 'all'
                    p = p[m.end():].strip()
                    lp = p.lower()
                    m2 = re.match(r'\(\s*(' + TIME + r')\s*-\s*(' + TIME + r')\s*\)\s*[:\-]?\s*', lp)
                    if m2:  # "Daily(7am-11pm):"
                        p = '%s-%s: %s' % (m2.group(1), m2.group(2), p[m2.end():])
                        lp = p.lower()
                    break
        windows = []
        while True:
            lp = p.lower()
            m = WINDOW.match(lp)
            if m:
                windows.append((tmin(m.group(1)), tmin(m.group(2), True)))
                p = p[m.end():]
                m3 = re.match(r'\s*(?:&|and|,)\s*', p)
                if m3 and WINDOW.match(p[m3.end():].lower()):
                    p = p[m3.end():]
                    continue
                break
            m = WINDOW_BARE12.match(lp)
            if m:
                windows.append((0, tmin(m.group(1), True)))
                p = p[m.end():]
                break
            m = AFTER.match(lp)
            if m:
                windows.append(('aft', tmin(m.group(1) or m.group(2))))
                p = p[m.end():]
                break
            m = BEFORE.match(lp)
            if m:
                windows.append(('bef', tmin(m.group(1))))
                p = p[m.end():]
                break
            break
        if not windows and clauses and not days and not re.match(r'\s*(?:\$|s\$|free)', p.lower()) is None and clauses[-1][1] and False:
            pass
        clauses.append((days, windows, p.strip(' :;,.')))
    # pieces that don't start with a window or qualifier but follow one belong to the previous clause
    merged = []
    for days, windows, rate in clauses:
        if merged and not windows and days is None and re.match(r'(?:s?\$|1st|first)', rate.lower()) and merged[-1][2] and \
                re.search(r'1st|first', merged[-1][2].lower()) and not re.search(r'sub|every', merged[-1][2].lower()):
            d0, w0, r0 = merged[-1]
            merged[-1] = (d0, w0, r0 + '; ' + rate)
        else:
            merged.append((days, windows, rate))
    return merged


def same_as(text):
    t = text.strip().lower()
    if t in ('', '-', 'na', 'n.a.', 'nil'):
        return 'blank'
    if re.search(r'\bbut\b', t):
        return None
    if re.fullmatch(r'(?:charges?\s*)?same as (?:wk ?days?|weekdays?|mon(?:day)?\s*-\s*fri(?:day)?)\.?', t):
        return 'week'
    if re.fullmatch(r'(?:charges?\s*)?same as sat(?:urday)?\.?', t):
        return 'sat'
    return None


def group_segments(field_texts, group_days, extra_days=()):
    """Clauses from one or more fields -> {day: [segments]} for the days in group_days.
    extra_days are only filled by clauses that name them explicitly (e.g. "Fri/Sat-Sun/PH:" in the Saturday field)."""
    per_day = {d: [] for d in list(group_days) + list(extra_days)}
    clauses = []
    for txt in field_texts:
        clauses += split_clauses(txt)
    if not clauses:
        raise ValueError('empty')
    starts = []
    for days, windows, rate in clauses:
        for w in windows:
            if w[0] not in ('aft', 'bef'):
                starts.append(w[0])
    for days, windows, rate in clauses:
        if not rate:
            raise ValueError('no rate')
        seg = parse_rate(rate)
        ds = group_days if days in (None, 'all') else [d for d in days if d in group_days or d in extra_days]
        if days not in (None, 'all') and not ds:
            continue  # e.g. "Fri: ..." inside the Saturday field
        wins = windows or [(0, 0)]   # no window: the whole day (later, windowed clauses override it)
        for w in wins:
            if w[0] == 'aft':
                f = w[1]
                # "Aft 5pm" with a daytime window starting 7am -> 5pm..7am next morning;
                # with no other window, until midnight (the all-day rate takes over again)
                others = [x for x in starts if x != f]
                t = min(others) if others else (0 if f else 420)
                ww = (f, t)
                order = 2
            elif w[0] == 'bef':
                ww = (0, w[1])
                order = 1
            else:
                ww = w
                order = 0 if ww[0] == ww[1] and not windows else 1
            s = dict(seg, f=ww[0], t=ww[1])
            for d in ds:
                per_day[d].append((order, s))
    whole = [c for c in clauses if not c[1] and c[0] in (None, 'all')]
    if len(whole) > 1 and len({json.dumps(parse_rate(c[2]), sort_keys=True) for c in whole}) > 1:
        raise ValueError('two all-day rates, no times: ambiguous')
    out = {}
    for d, segs in per_day.items():
        if d in extra_days and not segs:
            continue
        out[d] = [s for _, s in sorted(segs, key=lambda x: x[0])]
    return out


# Obvious typos in LTA's list (checked against the other fields of the same car park)
TYPOS = {
    'Century Square': [('6.01am-3am', '6.01pm-3am')],
    'United Square Shopping Mall': [('7pm-6pm', '7am-6pm')],
}


def parse_lta(rows, name=''):
    """rows: [{'w1','w2','sa','su'}] (one rate set) -> sched profile, or raise ValueError."""
    r = dict(rows[0])
    for k in ('w1', 'w2', 'sa', 'su'):
        for a, b in TYPOS.get(name, []):
            r[k] = (r.get(k) or '').replace(a, b)
    w1, w2, sa, su = (r.get(k, '') or '' for k in ('w1', 'w2', 'sa', 'su'))
    week_fields = [w1] + ([w2] if w2 and same_as(w2) != 'blank' and w2.strip() != w1.strip() and not same_as(w2) else [])
    if same_as(w1):
        raise ValueError('weekday rate missing')
    days = {}
    explicit_week_only = bool(re.match(r'\s*(mon\s*-\s*fri|weekdays?)', w1, re.I))
    week = group_segments(week_fields, WEEK)
    days.update(week)
    sa_kind = same_as(sa)
    if sa_kind == 'week' or (sa_kind == 'blank' and not explicit_week_only):
        sat = {6: week[1]}
    elif sa_kind == 'blank':
        sat = {}
    else:
        sat = group_segments([sa], [6, 7, 8], extra_days=[5])
        if 5 in sat:  # Friday rates given with the weekend: they replace the weekday ones except where Friday was named
            fri_named = any(c[0] not in (None, 'all') and 5 in c[0] for f in week_fields for c in split_clauses(f))
            days[5] = sat.pop(5) if not fri_named else days[5]
    days.update(sat)
    su_kind = same_as(su)
    if su_kind == 'sat' or (su_kind == 'blank' and sa_kind not in ('blank',) and not explicit_week_only):
        if 6 in sat:
            days[7] = sat.get(7, sat[6])
            days[8] = sat.get(8, sat[6])
    elif su_kind == 'week' or (su_kind == 'blank' and sa_kind in ('week', 'blank') and not explicit_week_only):
        days[7] = days[8] = week[1]
    elif su_kind == 'blank':
        for d in (7, 8):
            days.pop(d, None)
    else:
        sun = group_segments([su], [7, 8])
        days.update(sun)
    # collapse identical day schedules
    sched = []
    for d in sorted(days):
        segs = days[d]
        if not segs:
            continue
        for e in sched:
            if e['segs'] == segs:
                e['d'].append(d)
                break
        else:
            sched.append({'d': [d], 'segs': segs})
    if not sched:
        raise ValueError('nothing parsed')
    return {'cur': 'SGD', 'kind': 'sched', 'sched': sched, 'src': 'lta'}


if __name__ == '__main__':
    here = pathlib.Path(__file__).parent
    rows = json.loads((here / '.cache' / 'lta_rates.json').read_text())
    seen, ok, bad = set(), 0, []
    for r in rows:
        if r['carpark'] in seen:
            continue
        seen.add(r['carpark'])
        rr = [{'w1': r['weekdays_rate_1'], 'w2': r['weekdays_rate_2'], 'sa': r['saturday_rate'], 'su': r['sunday_publicholiday_rate']}]
        try:
            parse_lta(rr, r['carpark'])
            ok += 1
        except (ValueError, KeyError, IndexError) as e:
            bad.append((r['carpark'], str(e)[:90]))
    print(f'parsed {ok} of {len(seen)}')
    for n, e in bad:
        print(f'  {n[:45]:45} {e}')
