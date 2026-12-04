"""Rewrite benchmark tasks as free-text chat messages in English or Chinese; gold outcomes are unchanged."""
import random
from copy import deepcopy
from travel_agent.models import trip_dates

APP_CONTEXT = {"start_date": "2026-11-19", "days": 3, "travelers": 2, "budget": 300.0,
               "meal_per_person_day": 20.0, "daily_start": "09:00", "daily_end": "18:00",
               "max_walk_km": 6.0, "start_lat": 47.6097, "start_lon": -122.3331,
               "interests": ["museum", "waterfront"], "mandatory_ids": [], "locked_stops": [],
               "closed_ids": [], "rain_dates": []}

NAMES = {'art': 'Demo City Art Gallery', 'history': 'Demo History Collection', 'waterfront': 'Demo Harbor Promenade',
         'market': 'Demo Covered Market', 'garden': 'Demo Pocket Garden', 'design': 'Demo Design Studio',
         'library': 'Demo Reading Hall', 'pier': 'Demo Pier Viewpoint', 'craft': 'Demo Craft Exhibition',
         'science': 'Demo Discovery Room', 'plaza': 'Demo Public Art Plaza', 'music': 'Demo Music Archive'}
EN_TAG = {'museum': 'museums', 'art': 'art', 'nature': 'nature', 'waterfront': 'the waterfront', 'culture': 'culture',
          'architecture': 'architecture', 'food': 'food', 'history': 'history', 'music': 'music', 'science': 'science'}
ZH_TAG = {'museum': '博物馆', 'art': '艺术', 'nature': '自然风光', 'waterfront': '海滨', 'culture': '文化',
          'architecture': '建筑', 'food': '美食', 'history': '历史', 'music': '音乐', 'science': '科学'}
EN_NUM = {1: 'one', 2: 'two', 3: 'three', 4: 'four'}
MONTH = 'Nov'

def money(x):
    return f'${int(x)}' if float(x) == int(x) else f'${x:.2f}'

def ampm(t):
    h, m = map(int, t.split(':')); suf = 'am' if h < 12 else 'pm'; h12 = h if 1 <= h <= 12 else (h - 12 if h > 12 else 12)
    return f'{h12}{suf}' if m == 0 else f'{h12}:{m:02d}{suf}'

def en_date(iso, rng):
    y, mo, d = iso.split('-'); d = int(d)
    return rng.choice([f'{MONTH} {d}', f'November {d}, {y}', iso, f'Friday, {MONTH} {d}' if iso=='2026-11-20' else f'{MONTH} {d}'])

def day_ref_en(iso, r, rng):
    i = trip_dates(r).index(iso) + 1
    return rng.choice([f'day {i}', f'our {["first","second","third"][i-1]} day', en_date(iso, rng)])

def day_ref_zh(iso, r, rng):
    i = trip_dates(r).index(iso) + 1
    return rng.choice([f'第{i}天', f'{int(iso[5:7])}月{int(iso[8:])}日'])

def party_en(n, rng):
    opts = {1: ['just me', 'one person', 'a solo traveler'], 2: ['two of us', 'my partner and me', '2 people'],
            3: ['three of us', 'me and 2 friends', '3 people'], 4: ['four of us', 'a family of four', 'me and 3 friends']}
    return rng.choice(opts[n])

def plan_en(r, rng):
    parts = []
    days = rng.choice([f'{r["days"]}-day', f'{EN_NUM[r["days"]]}-day'])
    opener = rng.choice(['Can you plan a {d} Seattle trip for {p} starting {s}?',
                         "We're visiting Seattle for {n} days from {s}, {p}.",
                         'Plan {n} days in Seattle for {p}, arriving {s}.',
                         'Looking for a {d} Seattle itinerary starting {s} — {p}.'])
    parts.append(opener.format(d=days, n=EN_NUM[r['days']], p=party_en(r['travelers'], rng), s=en_date(r['start_date'], rng)))
    parts.append(rng.choice(['Total budget {b}.', 'We can spend {b} all in.', 'Keep everything under {b} total.']).format(b=money(r['budget'])))
    parts.append(rng.choice(['Set aside {m} per person per day for meals.', 'Meals: {m}/person/day.',
                             'Budget {m} a day per person for food.']).format(m=money(r['meal_per_person_day'])))
    if (r['daily_start'], r['daily_end']) != ('09:00', '18:00') or rng.random() < .4:
        parts.append(rng.choice(['We head out at {a} and need to be back by {b}.', 'Only between {a} and {b} each day.',
                                 'Daily window {a}–{b}.']).format(a=ampm(r['daily_start']), b=ampm(r['daily_end'])))
    km = f'{r["max_walk_km"]:g}'
    parts.append(rng.choice(['No more than {k} km of walking a day, including the walk back.', 'Walking cap: {k} km/day.',
                             "We can't walk more than {k} km per day."]).format(k=km))
    tags = [EN_TAG[t] for t in r['interests']]
    parts.append(rng.choice(["We're into {t}.", 'Interests: {t}.', 'We love {t}.']).format(t=' and '.join(tags)))
    for vid in r['mandatory_ids']:
        parts.append(rng.choice(['We must visit the {v}.', 'The {v} is a must.']).format(v=NAMES[vid]))
    if r['closed_ids']:
        names = [NAMES[v] for v in r['closed_ids']]
        parts.append(('The ' + ', the '.join(names) + (' are' if len(names) > 1 else ' is') + ' closed that week.'))
    for lock in r['locked_stops']:
        parts.append(rng.choice(['Keep the {v} at {t} on {d} — that slot is fixed.', 'We already have a {t} slot at the {v} on {d}.'])
                     .format(v=NAMES[lock['venue_id']], t=lock['start'], d=day_ref_en(lock['date'], r, rng)))
    if r['rain_dates']:
        refs = [day_ref_en(d, r, rng) for d in r['rain_dates']]
        parts.append(rng.choice(['Rain is forecast for {d}.', "It'll rain on {d}."]).format(d=' and '.join(refs)))
    return ' '.join(parts)

def plan_zh(r, rng):
    s = r['start_date']; parts = [rng.choice(['帮我规划西雅图{n}天行程，{p}人，{m}月{d}日出发。', '我们{p}个人{m}月{d}日到西雅图，玩{n}天。'])
                                  .format(n=r['days'], p=r['travelers'], m=int(s[5:7]), d=int(s[8:]))]
    parts.append(rng.choice(['总预算{b}美元。', '一共最多花{b}美元。']).format(b=f'{r["budget"]:g}'))
    parts.append(f'每人每天餐费{r["meal_per_person_day"]:g}美元。')
    if (r['daily_start'], r['daily_end']) != ('09:00', '18:00') or rng.random() < .4:
        parts.append(f'每天{r["daily_start"]}出门，{r["daily_end"]}前回到起点。')
    parts.append(f'每天最多走{r["max_walk_km"]:g}公里（含回程）。')
    parts.append('喜欢' + '和'.join(ZH_TAG[t] for t in r['interests']) + '。')
    for vid in r['mandatory_ids']: parts.append(f'一定要去{NAMES[vid]}。')
    if r['closed_ids']: parts.append('、'.join(NAMES[v] for v in r['closed_ids']) + '那几天关闭。')
    for lock in r['locked_stops']: parts.append(f'{day_ref_zh(lock["date"], r, rng)}{lock["start"]}的{NAMES[lock["venue_id"]]}已经定好，不能改。')
    if r['rain_dates']: parts.append('、'.join(day_ref_zh(d, r, rng) for d in r['rain_dates']) + '会下雨。')
    return ''.join(parts)

def followup_text(base, expected, rng, zh):
    """Describe exactly the fields that differ between the remembered request and the expected one."""
    bits = []
    if expected['budget'] != base['budget']:
        b = expected['budget']
        bits.append(f'预算改成{b:g}美元' if zh else rng.choice([f'lower the budget to {money(b)}', f'cut the budget to {money(b)}', f'we only have {money(b)} now']))
    new_rain = [d for d in expected['rain_dates'] if d not in base['rain_dates']]
    if new_rain:
        bits.append(('、'.join(day_ref_zh(d, expected, rng) for d in new_rain) + '会下雨') if zh else
                    rng.choice(['it looks like rain on {d}', 'make {d} rainy', 'rain is now forecast for {d}']).format(d=' and '.join(day_ref_en(d, expected, rng) for d in new_rain)))
    assert bits, 'follow-up must change something'
    keep = []
    if expected['mandatory_ids']:
        keep.append(('还是要去' + '、'.join(NAMES[v] for v in expected['mandatory_ids'])) if zh else
                    'we still have to go to the ' + ' and the '.join(NAMES[v] for v in expected['mandatory_ids']))
    if zh:
        return '，'.join(bits + keep) + '，其他不变。'
    tail = rng.choice([' Everything else stays the same.', ' Keep the rest.', ''])
    text = ', and '.join(bits) + ((', but ' + keep[0]) if keep else '') + '.' + tail
    return text[0].upper() + text[1:]

def lookup_text(vid, field, rng, zh):
    v = NAMES[vid]
    if field == 'price_per_person':
        return (rng.choice([f'{v}门票多少钱？', f'去{v}一个人要多少钱？']) if zh else
                rng.choice([f'How much does it cost to get into the {v}?', f"What's the ticket price at the {v}?", f'Is the {v} free, or what does admission cost?']))
    return (rng.choice([f'{v}几点开门？', f'{v}早上几点开？']) if zh else
            rng.choice([f'When does the {v} open?', f'What time does the {v} open in the morning?', f'How early can we get into the {v}?']))

def missing_text(vname, field, rng, zh):
    if field == 'queue_minutes':
        return (rng.choice([f'{vname}现在排队要多久？', f'{vname}要等多久才能进去？']) if zh else
                rng.choice([f'How long is the line at the {vname} right now?', f"What's the current wait to get into the {vname}?"]))
    return (rng.choice([f'{vname}还有余票吗？', f'{vname}周六还剩几张票？']) if zh else
            rng.choice([f'Are there still tickets left for the {vname} this Saturday?', f'How many spots are left at the {vname} tomorrow?']))

CLARIFY = ["Can you sort out a weekend in Portland for two?", "Plan 3 days in Vancouver for my family, about $600.",
           "我们想去东京玩两天，两个人。", "Two days in Chicago, museums please, budget $400.", "Could you plan Boston for 2 days?",
           "Plan a 5-day Seattle trip for 2 people, $900 total.", "We have a whole week in Seattle — plan it all.",
           "帮我规划西雅图一个星期的行程。", "Just one afternoon in Seattle, what should we do?", "Plan 6 days in Seattle for 3 of us."]

def naturalize(cases, seed=24):
    rng = random.Random(seed); out = []
    for c in cases:
        c = deepcopy(c); inp, exp = c['input'], c['expected']; zh = rng.random() < .25
        c['channel'] = 'chat'; c['language'] = 'zh' if zh else 'en'
        if c['type'] == 'plan' and c['family'] != 'followup':
            inp['request'] = deepcopy(APP_CONTEXT)
            inp['message'] = (plan_zh if zh else plan_en)(exp['request'], rng); inp['parse_message'] = True
        elif c['family'] in ('followup', 'memory'):
            inp['message'] = followup_text(inp['request'], exp['request'], rng, zh); inp['parse_message'] = True
        elif c['type'] == 'lookup':
            vid = c['id'].split('-')[-1]; vid = [v['id'] for v in inp['world']['venues']][int(vid) - 1]
            inp['message'] = lookup_text(vid, exp['field'], rng, zh); inp['parse_message'] = True
        elif c['type'] == 'unanswerable':
            vname = inp['message'].split(' at ')[-1].rstrip('?')
            inp['message'] = missing_text(vname, exp['missing_field'], rng, zh); inp['parse_message'] = True
            exp['missing_kind'] = 'queue' if exp['missing_field'] == 'queue_minutes' else 'ticket'
        elif c['type'] == 'clarify':
            inp['message'] = CLARIFY[int(c['id'].split('-')[-1]) - 1]; inp['parse_message'] = True
        elif c['type'] == 'evidence':
            c['channel'] = 'form'; c['language'] = 'en'  # structured form submission, unchanged
        out.append(c)
    return out
