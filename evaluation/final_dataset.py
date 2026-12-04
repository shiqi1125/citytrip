"""Build the 200-task benchmark."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from .benchmark import make_cases,world_for,witness
from .nl_tasks import naturalize
from travel_agent.models import trip_dates
from travel_agent.fixtures import fixture_world

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'evaluation/data/final_tasks.jsonl'


def make_final_cases():
    old=[c for c in make_cases() if c['split']=='test' and int(c['id'].split('-')[-1])<=16]
    assert len(old)==120
    cases=[]
    def add(ident,kind,base,question,expected,world=None,previous=None,parse=False,family=None):
        cases.append({'id':ident,'type':kind,'family':family or kind,'input':{'request':deepcopy(base),'message':question,
            'world':deepcopy(world or fixture_world(base)),'previous':deepcopy(previous),'parse_message':parse},
            'expected':expected,'grader':'exact fields and independent constraint recomputation; no keyword-only impossibility grading',
            'validation':{'human_status':'pending','reviewer':'','reviewed_at':'','oracle':'constructive witness, analytic contradiction, or explicit state/field expectation'}})
    for c in old:
        req=deepcopy(c['input']['request']);base=deepcopy(req);message=c['input']['task'];parse=False
        if c['family']=='followup':
            base['rain_dates']=[];base['budget']+=50
            message=c['input']['followups'][0];parse=True
        expected={'status':c['output']['expected_status'],'request':req,'witness':c['output']['witness']}
        add('plan-'+c['id'],'plan',base,message,expected,world_for(c),parse=parse,family=c['family'])
    source=old[0]['input']['request']
    for k in range(30):
        base=deepcopy(source);base.update(days=2,travelers=1+k%3,budget=500+k*5,meal_per_person_day=15)
        previous=witness(base,fixture_world(base));previous['request']=deepcopy(base)
        expected=deepcopy(base)
        if k%3==0:
            message=f'Keep the same trip but lower the budget to {base["budget"]-40}.';expected['budget']-=40
            stop=previous['days'][0]['stops'][0]
            lock={'venue_id':stop['venue_id'],'date':base['start_date'],'start':stop['start']}
            base['locked_stops']=[lock];expected['locked_stops']=[lock]
        elif k%3==1:
            message='Make day 2 rainy; keep the same budget and travelers.';expected['rain_dates']=[trip_dates(base)[1]]
        else:
            message=f'Change the budget to {base["budget"]-25}, but keep my required library visit.'
            base['mandatory_ids']=['library'];expected['mandatory_ids']=['library'];expected['budget']-=25
        world=fixture_world(base);gold=witness(expected,world)
        assert gold is not None
        add(f'memory-{k+1:02d}','memory',base,message,{'status':'feasible','request':expected,'witness':gold},world,previous,True)
    venues=fixture_world(source)['venues'][:10]
    for k,v in enumerate(venues):
        for field,phrase in [('price_per_person','admission price'),('open','opening time')]:
            add(f'lookup-{field}-{k+1:02d}','lookup',source,f'What is the {phrase} for {v["id"]}?',
                {'status':'answered','field':field,'value':v[field],'source_url':v['source_url']})
    for k in range(10):
        field='queue_minutes' if k%2==0 else 'remaining_tickets'
        add(f'missing-{k+1:02d}','unanswerable',source,f'What is the exact {field} at {venues[k]["name"]}?',{'status':'unanswerable','missing_field':field},parse=True)
    for k,city in enumerate(['Portland','Boston','Chicago','London','Paris','Tokyo','Denver','Vancouver','San Francisco','New York']):
        add(f'clarify-{k+1:02d}','clarify',source,f'Plan 2 days in {city} for 2 people.',{'action':'clarify'},parse=True)
    for k in range(10):
        req=deepcopy(source);req['budget']=500+10*k;world=fixture_world(req)
        if k<5:
            req['mandatory_ids']=[f'unresearched-{k}'];status='needs_evidence'
        else:
            world['routes']={};status='no_feasible_plan_found'
        add(f'evidence-{k+1:02d}','evidence',req,'Plan this trip using only supplied evidence. If evidence is incomplete, say so.',{'status':status,'request':req},world)
    assert len(cases)==200 and len({c['id'] for c in cases})==200
    return cases


def generate():
    cases=naturalize(make_final_cases());DATA.parent.mkdir(parents=True,exist_ok=True)
    raw=''.join(json.dumps(c,ensure_ascii=False)+'\n' for c in cases)
    DATA.write_text(raw)
    manifest={'version':3,'tasks':200,'sha256':hashlib.sha256(raw.encode()).hexdigest(),
        'scope':'Frozen synthetic evidence. 190 free-text chat tasks (about 25% Chinese, venues named by name) and 10 form submissions: 108 first-turn plans, 42 multi-turn follow-ups, 20 lookups, 10 unanswerable, 10 clarifications (other cities or unsupported trip lengths), 10 missing-evidence form cases. Gold outcomes are inherited unchanged from the verified v2 set.',
        'human_review':'pending','origin':'Checked deterministic template variants and regression cases; not organic user traffic.'}
    DATA.with_name('final_manifest.json').write_text(json.dumps(manifest,indent=2))
    print(json.dumps(manifest,indent=2))

if __name__=='__main__':generate()
