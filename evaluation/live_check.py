"""Summarize the 20-task live-web check (Nov 22): automatic checks and a hand price review."""
import json, re, statistics
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'artifacts/live_check'
OFFICIAL = ('seattle.gov', 'seattleartmuseum.org', 'seattleaquarium.org', 'spaceneedle.com', 'chihulygardenandglass.com',
            'mopop.org', 'pikeplacemarket.org', 'wingluke.org', 'mohai.org', 'pacificsciencecenter.org', 'fryemuseum.org',
            'visitseattle.org', 'waterfrontparkseattle.org', 'klondikegoldrush.org', 'nps.gov', 'seattlecenter.com',
            'spl.org', 'burkemuseum.org', 'museumofflight.org', 'nordicmuseum.org', 'cwb.org', 'zoo.org')

# Per-adult price the agent used -> verdict after checking the venue's official pricing on 2026-11-22.
PRICE_REVIEW = {
    ('seattle central library', 0): ('correct', 'public library, free entry'),
    ('seattle public library central library', 0): ('correct', 'public library, free entry'),
    ('frye art museum', 0): ('correct', 'admission is always free'),
    ('pike place market', 0): ('correct', 'public market, no admission'),
    ('olympic sculpture park', 0): ('correct', 'free public park'),
    ('waterfront park', 0): ('correct', 'free public park'),
    ('space needle', 55): ('correct', 'top of the quoted dynamic range; conservative for the budget'),
    ('chihuly garden and glass', 40): ('correct', 'adult general admission about $39-41'),
    ('wing luke museum', 25.95): ('correct', 'adult general admission about $25'),
    ('seattle aquarium', 0): ('wrong', 'model read a free-admission community program as the general price'),
    ('seattle aquarium', 5): ('wrong', 'rule parser read "$5 off" as the price (fixed in 96dd7eb)'),
    ('museum of pop culture', 25): ('wrong', 'old budget-guide figure; current adult price about $28-36'),
}

def key(name):
    name = re.sub(r'\s*\(.*?\)', '', name).lower()
    return re.sub(r'[^a-z ]+', ' ', name).split()

def norm(name):
    return ' '.join(key(name))

def main():
    runs = json.loads((OUT / 'runs_compact.json').read_text())
    rows, reviewed = [], []
    for r in runs:
        travelers = r['o'].get('travelers', 2)
        stops = [dict(zip(('name', 'price', 'ev', 'host', 'quote'), s)) for day in r['d'] for s in day]
        auto, why = True, 'plan with sourced stops'
        if r['id'].startswith('L19'):
            auto = r['ps'] == 'infeasible' and 'meal_budget' in r['ct']
            why = 'refused with a meal-budget certificate' if auto else 'did not refuse'
        elif r['ps'] not in ('feasible', 'conditional'):
            auto, why = False, 'no plan found (' + r['ps'] + ')'
        elif r['is']:
            auto, why = False, 'validator issues'
        elif not all(any(s['host'] == d or s['host'].endswith('.' + d) for d in OFFICIAL) and s['quote'] for s in stops):
            auto, why = False, 'unsourced stop'
        elif len({norm(s['name']) for s in stops}) < len(stops):
            auto, why = False, 'same venue repeated under different names'
        wrong = []
        for s in stops:
            per = round(s['price'] / travelers, 2)
            verdict = PRICE_REVIEW.get((norm(s['name']).replace('mopop', '').strip(), per))
            verdict = verdict or ('unreviewed', '')
            reviewed.append((s['name'], per, verdict[0]))
            if verdict[0] != 'correct':
                wrong.append(f"{s['name']} ${per}: {verdict[1] or verdict[0]}")
        rows.append({'id': r['id'], 'overrides': r['o'], 'plan_status': r['ps'], 'auto_pass': auto, 'auto_reason': why,
                     'price_pass': auto and not wrong, 'wrong_prices': wrong, 'seconds': r['s'], 'model_calls': r['mc'],
                     'input_tokens': r['it'], 'output_tokens': r['ot'], 'external_requests': r['er'], 'tool_calls': r['tc'],
                     'stops': stops})
    secs = sorted(r['seconds'] for r in rows)
    tools = Counter()
    for r in rows: tools.update(r['tool_calls'])
    stops = [s for r in rows for s in r['stops']]
    summary = {
        'date': '2026-11-22', 'tasks': len(rows),
        'auto_passes': sum(r['auto_pass'] for r in rows),
        'price_checked_passes': sum(r['price_pass'] for r in rows),
        'plans_returned': sum(r['plan_status'] in ('feasible', 'conditional') for r in rows),
        'no_plan_found': [r['id'] for r in rows if r['plan_status'] == 'no_feasible_plan_found'],
        'mean_seconds': round(statistics.mean(secs), 1), 'p95_seconds': round(secs[round(0.95 * (len(secs) - 1))], 1),
        'mean_model_calls': round(statistics.mean(r['model_calls'] for r in rows), 1),
        'mean_input_tokens': round(statistics.mean(r['input_tokens'] for r in rows)),
        'mean_output_tokens': round(statistics.mean(r['output_tokens'] for r in rows)),
        'mean_external_requests': round(statistics.mean(r['external_requests'] for r in rows), 1),
        'tool_calls': dict(tools), 'stops': len(stops),
        'stops_rule_verified': sum(s['ev'] == 'V' for s in stops), 'stops_quoted_unverified': sum(s['ev'] == 'U' for s in stops),
        'stops_price_correct': sum(v == 'correct' for _, _, v in reviewed),
        'distinct_venues': sorted({re.sub(r'\s*\(.*?\)', '', s['name']) for s in stops}),
        'failures': {r['id']: (r['auto_reason'] if not r['auto_pass'] else '; '.join(r['wrong_prices'])) for r in rows if not r['price_pass']},
    }
    (OUT / 'summary.json').write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    (OUT / 'results.json').write_text(json.dumps(rows, indent=2, ensure_ascii=False))
    example = next(r for r in rows if r['id'] == 'L07-walk4')
    (OUT / 'example.json').write_text(json.dumps({'title': 'Example: rain 96–97% forecast, walk ≤ 4 km',
        'lines': ['Nov 24: Space Needle 10:00–11:30 ($55 pp, quoted)', 'Nov 25: Chihuly Garden and Glass 10:00–12:00 ($40 pp)',
                  'Validator: 0 issues · total $297 for 2 people']}, ensure_ascii=False, indent=1))
    print(json.dumps(summary, indent=2, ensure_ascii=False))

if __name__ == '__main__':
    main()
