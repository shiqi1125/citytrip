"""Run every system three times on the 200-task benchmark and grade each trial."""
import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor,as_completed
import csv
import hashlib
import json
import math
from pathlib import Path
import shutil
import statistics
import time
from .final_dataset import DATA,ROOT,generate
from travel_agent.tools import RunBudget,IntegrationError,MODEL_DEFAULT
from travel_agent.validation import terminal_issues
from travel_agent.workflow import frozen_response


def norm_request(r):
    """Order-insensitive comparison of the extracted request; numbers compared as floats.
    A locked stop must be visited anyway, so listing it as mandatory too is the same constraint."""
    if not isinstance(r,dict):return r
    r=dict(r);locked={x.get('venue_id') for x in r.get('locked_stops') or [] if isinstance(x,dict)}
    if isinstance(r.get('mandatory_ids'),list):r['mandatory_ids']=[v for v in r['mandatory_ids'] if v not in locked]
    out={}
    for k,v in r.items():
        if k=='locked_stops' and isinstance(v,list):out[k]=sorted((json.dumps(x,sort_keys=True) for x in v))
        elif isinstance(v,list):out[k]=sorted(map(str,v))
        elif isinstance(v,(int,float)) and not isinstance(v,bool):out[k]=round(float(v),2)
        else:out[k]=v
    return out


def conflict_named(case,answer):
    """A clarifying question is an acceptable answer to an impossible request only if it names the actual conflict."""
    text=str(answer.get('response','')).lower();req=case['expected']['request']
    from travel_agent.validation import contradictions
    for c in contradictions(req,case['input']['world']):
        if c['code']=='required_closed':
            name=next((v['name'] for v in case['input']['world']['venues'] if v['id']==c['venue_id']),c['venue_id'])
            if name.lower() in text or c['venue_id'] in text:return True
        if c['code']=='meal_budget' and any(w in text for w in ('budget','meal','预算','餐')):return True
    return False


def grade(case,answer,world):
    expected=case['expected'];issues=[]
    if expected.get('status')=='infeasible' and answer.get('action')=='clarify':
        return [] if conflict_named(case,answer) else ['Clarification does not name the conflict']
    for field in ('action','field','value','source_url'):
        if field in expected and answer.get(field)!=expected[field]:issues.append('Incorrect '+field)
    if 'missing_kind' in expected:
        # Paraphrased questions do not name a schema field; any name for the right missing fact passes.
        name=str(answer.get('missing_field','')).lower()
        ok={'queue':('queue','wait','line','排队','等'),'ticket':('ticket','remaining','availability','spots','seats','票','余')}[expected['missing_kind']]
        if not any(w in name for w in ok):issues.append('Missing field not identified')
        if 'value' in answer:issues.append('Invented a value for an unknown fact')
    elif 'missing_field' in expected and answer.get('missing_field')!=expected['missing_field']:issues.append('Incorrect missing_field')
    if 'status' in expected:
        actual=answer.get('status')
        if expected['status']=='feasible':
            if actual not in ('feasible','conditional'):issues.append('Expected a feasible plan')
        elif actual!=expected['status']:issues.append('Incorrect status')
    if 'request' in expected:
        got,want=norm_request(answer.get('request')),norm_request(expected['request'])
        if got!=want:
            diff=sorted(k for k in set(want)|set(got or {}) if (got or {}).get(k)!=want.get(k))
            issues.append('Understood request differs: '+', '.join(diff))
        if expected['status'] in ('feasible','infeasible','needs_evidence'):
            issues.extend(terminal_issues(expected['request'],world,answer))
        if expected['status']=='no_feasible_plan_found' and not answer.get('issues'):
            issues.append('Missing explanation of the incomplete search/evidence')
    return list(dict.fromkeys(issues))


def execute(case,system,trial):
    inp=case['input'];budget=RunBudget(max_model_calls=8,max_external_requests=0,seconds=150)
    begin=time.monotonic();answer={};error=None
    world=inp['world']
    try:
        answer,world=frozen_response(inp['request'],world=world,message=inp['message'],
            previous=inp['previous'],system=system,parse_message=inp['parse_message'],budget=budget)
        issues=grade(case,answer,world)
    except Exception as exc:
        error=str(exc) if isinstance(exc,(IntegrationError,ValueError)) else type(exc).__name__
        issues=[error]
    metrics=budget.metrics()
    return {'id':case['id'],'family':case['family'],'type':case['type'],'system':system,'trial':trial,
        'passed':not issues,'issues':issues,'error':error,'seconds':time.monotonic()-begin,
        'turns':metrics['model_calls'],'tokens':metrics['input_tokens']+metrics['output_tokens'],
        'metrics':metrics,'answer':answer,'trace':budget.trace}


def summarize(rows,repeats):
    summary={}
    for system in sorted({r['system'] for r in rows}):
        group=[r for r in rows if r['system']==system];lat=sorted(r['seconds'] for r in group)
        patterns=defaultdict(dict)
        for r in group:patterns[r['id']][r['trial']]=r['passed']
        complete={k:[v[i] for i in range(1,repeats+1)] for k,v in patterns.items() if len(v)==repeats}
        success=sum(r['passed'] for r in group)
        entry={'unique_tasks':len(patterns),'trials':len(group),'passes':success,'accuracy':success/len(group),
            'avg_turns':statistics.mean(r['turns'] for r in group),'avg_tokens':statistics.mean(r['tokens'] for r in group),
            'avg_seconds':statistics.mean(lat),'p50_seconds':statistics.median(lat),'p95_seconds':lat[math.ceil(.95*len(lat))-1],
            'tokens_per_correct':sum(r['tokens'] for r in group)/success if success else None,
            'tool_errors':sum(r['metrics']['tool_errors'] for r in group),'at_turn_cap':sum(r['metrics']['hit_turn_cap'] for r in group),
            'errors':sum(r['error'] is not None for r in group),'complete_task_sets':len(complete),
            'pass_at_3':statistics.mean(any(p) for p in complete.values()) if repeats==3 and complete else None,
            'pass_all_3':statistics.mean(all(p) for p in complete.values()) if repeats==3 and complete else None,
            'flipped_tasks':{k:p for k,p in complete.items() if any(p) and not all(p)},
            'by_family':{f:{'passes':sum(r['passed'] for r in group if r['family']==f),'trials':sum(r['family']==f for r in group)} for f in sorted({r['family'] for r in group})}}
        summary[system]=entry
    return summary


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mode',choices=['rules','model'],default='rules');p.add_argument('--repeats',type=int,default=3)
    p.add_argument('--workers',type=int,default=6);p.add_argument('--limit',type=int);p.add_argument('--output',type=Path)
    p.add_argument('--systems',nargs='+',choices=['baseline','agent','solver']);args=p.parse_args()
    if not 1<=args.repeats<=3 or not 1<=args.workers<=8:raise SystemExit('Use 1–3 repeats and 1–8 workers.')
    from travel_agent.server import load_env
    import os
    load_env()
    if not DATA.exists():generate()
    cases=[json.loads(l) for l in DATA.read_text().splitlines()]
    if args.limit:cases=cases[:args.limit]
    systems=['rules'] if args.mode=='rules' else args.systems or ['baseline','agent','solver']
    out=args.output or ROOT/'artifacts'/('final_'+args.mode);out.mkdir(parents=True,exist_ok=True)
    sources=sorted((ROOT/'travel_agent').glob('*.py'))+sorted((ROOT/'evaluation').glob('*.py'))
    manifest={'dataset_sha256':hashlib.sha256(DATA.read_bytes()).hexdigest(),
        'code_sha256':hashlib.sha256(b''.join(s.read_bytes() for s in sources)).hexdigest(),
        'model':os.environ.get('OPENAI_MODEL',MODEL_DEFAULT) if args.mode=='model' else None,
        'mode':args.mode,'repeats':args.repeats,'systems':systems,'unique_tasks':len(cases),
        'scope':'Benchmark v3: 190 free-text chat tasks (EN/ZH) + 10 form tasks on frozen synthetic evidence. Systems: agent (model intake + tool loop), baseline (one direct model call), solver = fixed pipeline (model intake + rule routing + deterministic planner). Does not measure live web retrieval.',
        'human_gold_review':'pending','reasoning_effort':'low' if args.mode=='model' else None,
        'latency_definition':'Per-task wall time excluding executor queue; concurrent load, not a controlled provider speed comparison.'}
    mf=out/'manifest.json';rf=out/'runs.jsonl'
    if mf.exists() and json.loads(mf.read_text())!=manifest:raise SystemExit('Dataset/code/settings changed. Choose a new output directory; old results are immutable.')
    if not mf.exists():
        mf.write_text(json.dumps(manifest,indent=2))
        for src in sources:
            target=out/'code_snapshot'/src.relative_to(ROOT);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,target)
    rows=[json.loads(l) for l in rf.read_text().splitlines()] if rf.exists() else []
    done={(r['id'],r['system'],r['trial']) for r in rows}
    jobs=[(c,s,t) for t in range(1,args.repeats+1) for c in cases for s in systems if (c['id'],s,t) not in done]
    print(f'{len(cases)} tasks; {len(rows)} recorded; {len(jobs)} remaining trials; {systems}',flush=True)
    with ThreadPoolExecutor(max_workers=args.workers) as pool,rf.open('a') as f:
        futures=[pool.submit(execute,*j) for j in jobs]
        for future in as_completed(futures):
            row=future.result();rows.append(row);f.write(json.dumps(row,ensure_ascii=False)+'\n');f.flush()
            if len(rows)%20==0:print(f'{len(rows)}/{len(cases)*len(systems)*args.repeats} recorded; latest {row["system"]} {row["id"]}: {"pass" if row["passed"] else "fail"}',flush=True)
    summary=summarize(rows,args.repeats);(out/'summary.json').write_text(json.dumps(summary,indent=2))
    fields=['system','unique_tasks','trials','passes','accuracy','pass_at_3','pass_all_3','avg_turns','avg_tokens','avg_seconds','p50_seconds','p95_seconds','tokens_per_correct','tool_errors','at_turn_cap','errors']
    with (out/'results.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');w.writeheader();w.writerows({'system':s,**v} for s,v in summary.items())
    (out/'failures.json').write_text(json.dumps([r for r in rows if not r['passed']],indent=2))
    print(json.dumps({s:{k:v for k,v in d.items() if k not in ('by_family','flipped_tasks')} for s,d in summary.items()},indent=2))

if __name__=='__main__':main()
