"""Summarize the 20-task live-web rerun (Nov 30) with a hand price review."""
import json, statistics
from pathlib import Path
T = [  # id, start, days, travelers, status, secs, model_calls, input_tokens, output_tokens, external_requests, stops[(date, name, party_price, host)]
 ("L01-default-2d","2026-12-03",2,2,"conditional",95,32,261887,2901,27,[("12-03","Seattle Art Museum",0,"seattleartmuseum.org"),("12-04","Space Needle",110,"spaceneedle.com"),("12-04","Chihuly Garden and Glass",80,"chihulygardenandglass.com")]),
 ("L02-default-3d","2026-12-03",3,2,"conditional",75,31,233348,2363,31,[("12-03","Seattle Art Museum",0,"seattleartmuseum.org"),("12-04","Seattle Public Library - Central Library",0,"spl.org"),("12-05","Olympic Sculpture Park",0,"seattleartmuseum.org")]),
 ("L03-budget150","2026-12-03",2,2,"conditional",85,30,293105,3002,26,[("12-03","Seattle Art Museum",0,"seattleartmuseum.org"),("12-03","Olympic Sculpture Park",0,"seattleartmuseum.org"),("12-04","Frye Art Museum",0,"fryemuseum.org")]),
 ("L04-art-3d-500","2026-12-03",3,2,"no_feasible_plan_found",135,32,250254,4393,24,[]),
 ("L05-history","2026-12-03",2,2,"conditional",58,22,136955,2326,21,[("12-03","Seattle Central Library",0,"spl.org"),("12-03","Wing Luke Museum",51.9,"wingluke.org"),("12-04","Seattle Art Museum",0,"seattleartmuseum.org"),("12-04","Museum of History & Industry (MOHAI)",50,"mohai.org")]),
 ("L06-science","2026-12-03",2,2,"conditional",88,33,316122,3086,28,[("12-03","Seattle Art Museum",0,"seattleartmuseum.org"),("12-04","Pike Place Market",0,"pikeplacemarket.org")]),
 ("L07-walk4","2026-12-03",2,2,"conditional",85,33,284763,2887,29,[("12-03","Seattle Central Library",0,"spl.org"),("12-03","Frye Art Museum",0,"fryemuseum.org"),("12-04","Seattle Art Museum",0,"seattleartmuseum.org")]),
 ("L08-walk10-3d","2026-12-03",3,2,"conditional",85,30,246423,2835,29,[("12-03","Seattle Art Museum",0,"seattleartmuseum.org"),("12-03","Seattle Asian Art Museum",0,"seattleartmuseum.org"),("12-04","Pike Place Market",0,"pikeplacemarket.org"),("12-05","Seattle Central Library",0,"spl.org")]),
 ("L09-solo-120","2026-12-03",2,1,"conditional",55,22,164457,1924,22,[("12-03","Seattle Art Museum",0,"seattleartmuseum.org"),("12-03","Pike Place Market",0,"pikeplacemarket.org"),("12-04","Seattle Central Library",0,"spl.org")]),
 ("L10-family4-600","2026-12-03",2,4,"conditional",65,23,187852,2450,22,[("12-03","Seattle Art Museum",0,"seattleartmuseum.org"),("12-04","Space Needle",220,"spaceneedle.com")]),
 ("L11-start-1128","2026-12-05",2,2,"conditional",70,29,280293,2914,23,[("12-05","Pike Place Market",0,"pikeplacemarket.org"),("12-05","Olympic Sculpture Park",0,"seattleartmuseum.org"),("12-06","Waterfront Park",0,"seattle.gov")]),
 ("L12-start-1130-3d","2026-12-04",3,2,"conditional",95,39,333151,4260,33,[("12-04","Pike Place Market",0,"pikeplacemarket.org"),("12-04","Olympic Sculpture Park",0,"seattle.gov"),("12-05","Waterfront Park (Pier 62)",0,"seattle.gov"),("12-06","Seattle Central Library",0,"spl.org")]),
 ("L13-short-day","2026-12-03",2,2,"conditional",65,24,189215,2135,23,[("12-03","Pike Place Market",0,"pikeplacemarket.org"),("12-03","Seattle Aquarium",10,"seattleaquarium.org"),("12-04","Seattle Art Museum",0,"seattleartmuseum.org"),("12-04","Seattle Central Library",0,"spl.org")]),
 ("L14-rain-override","2026-12-05",2,2,"conditional",100,35,315826,4403,27,[("12-05","Pike Place Market",0,"pikeplacemarket.org"),("12-06","Chihuly Garden and Glass",90,"chihulygardenandglass.com"),("12-06","Olympic Sculpture Park",0,"seattleartmuseum.org")]),
 ("L15-waterfront-parks","2026-12-03",2,2,"conditional",70,29,238797,2775,28,[("12-03","Seattle Art Museum",0,"seattleartmuseum.org"),("12-04","Waterfront Park",0,"seattle.gov"),("12-04","Pike Place Market",0,"pikeplacemarket.org"),("12-04","Olympic Sculpture Park",0,"seattleartmuseum.org")]),
 ("L16-meals40","2026-12-03",2,2,"conditional",70,25,165579,2170,23,[("12-03","Seattle Art Museum",0,"seattleartmuseum.org"),("12-03","Pike Place Market",0,"pikeplacemarket.org"),("12-04","Seattle Public Library Central Library",0,"spl.org")]),
 ("L17-start-seattle-center","2026-12-03",2,2,"conditional",80,31,300274,3421,26,[("12-03","Pike Place Market",0,"pikeplacemarket.org"),("12-03","Seattle Art Museum",0,"seattleartmuseum.org"),("12-03","Seattle Central Library",0,"spl.org"),("12-04","Olympic Sculpture Park (PACCAR Pavilion)",0,"seattleartmuseum.org")]),
 ("L18-start-pioneer-sq","2026-12-03",2,2,"conditional",50,24,174566,2054,23,[("12-03","Seattle Art Museum",0,"seattleartmuseum.org"),("12-03","Pike Place Market",0,"pikeplacemarket.org"),("12-03","Waterfront Park",0,"seattle.gov"),("12-04","Seattle Central Library",0,"spl.org")]),
 ("L19-impossible-budget80","2026-12-03",2,2,"infeasible",70,29,190540,2386,27,[]),
 ("L20-music","2026-12-03",2,2,"conditional",55,19,141253,2318,18,[("12-03","Seattle Central Library",0,"spl.org"),("12-03","Frye Art Museum",0,"fryemuseum.org"),("12-04","Seattle Art Museum",59.98,"seattleartmuseum.org"),("12-04","Space Needle",110,"spaceneedle.com")]),
]
# Per-adult price -> verdict after checking official pricing on 2026-11-30.
def verdict(date, name, per_adult):
    n = name.lower()
    if 'seattle art museum' in n and 'asian' not in n:
        if date == '12-03': return per_adult == 0, 'Free First Thursday (Dec 3) at all SAM locations'
        return per_adult >= 29, 'Dec 4 is not a free day; adult advance ticket $29.99'
    if 'asian art' in n: return per_adult == 0 and date == '12-03', 'Free First Thursday at all SAM locations'
    if 'aquarium' in n: return per_adult >= 23, 'adult tickets cost far more than $5'
    if 'space needle' in n: return per_adult == 55, 'top of quoted dynamic range'
    if 'chihuly' in n: return 39 <= per_adult <= 46, 'adult general admission about $40-45'
    if 'wing luke' in n: return abs(per_adult - 25.95) < 0.01, 'adult general admission $25.95'
    if 'mohai' in n: return per_adult == 25, 'adult admission $25'
    return per_adult == 0, 'free public venue (library, market, park, Frye)'
rows = []
for (tid, start, days, trav, status, secs, calls, it, ot, ext, stops) in T:
    reviewed = [(d, n, p / trav) + verdict(d, n, p / trav) for d, n, p, h in stops]
    auto = (status == 'infeasible') if tid.startswith('L19') else status in ('feasible', 'conditional')
    price_ok = auto and all(r[3] for r in reviewed)
    rows.append({'id': tid, 'start_date': start, 'days': days, 'travelers': trav, 'plan_status': status, 'auto_pass': auto,
                 'price_pass': price_ok, 'seconds': secs, 'model_calls': calls, 'input_tokens': it, 'output_tokens': ot,
                 'external_requests': ext, 'weather_provider': 'NWS (Open-Meteo rate-limited)',
                 'stops': [{'date': d, 'name': n, 'per_adult_price': round(pa, 2), 'price_correct': ok, 'note': why} for d, n, pa, ok, why in reviewed]})
stops = [s for r in rows for s in r['stops']]
summary = {'date': '2026-11-30', 'tasks': 20, 'auto_passes': sum(r['auto_pass'] for r in rows), 'price_checked_passes': sum(r['price_pass'] for r in rows),
           'plans_returned': sum(r['plan_status'] in ('feasible', 'conditional') for r in rows), 'stops': len(stops),
           'stops_price_correct': sum(s['price_correct'] for s in stops),
           'mean_seconds': round(statistics.mean(r['seconds'] for r in rows), 1), 'mean_model_calls': statistics.mean(r['model_calls'] for r in rows),
           'mean_input_tokens': round(statistics.mean(r['input_tokens'] for r in rows)), 'mean_output_tokens': round(statistics.mean(r['output_tokens'] for r in rows)),
           'mean_external_requests': statistics.mean(r['external_requests'] for r in rows),
           'failures': {r['id']: ('no plan found' if not r['auto_pass'] else '; '.join(f"{s['name']} ${s['per_adult_price']}: {s['note']}" for s in r['stops'] if not s['price_correct'])) for r in rows if not r['price_pass']},
           'notes': ['Dates moved to Dec 3-6 (default start Dec 3); L11/L14 start Dec 5 and L12 starts Dec 4 so the NWS 7-day forecast covers them, because Open-Meteo returned HTTP 429 to the server.',
                     'Seconds are wall time between job start and completion, polled every 4 s.']}
out = Path(__file__).parent
(out / 'results.json').write_text(json.dumps(rows, indent=1))
(out / 'summary.json').write_text(json.dumps(summary, indent=1))
print(json.dumps(summary, indent=1))
