"""Write static/evaluation-data.json for the /evaluation page from the final benchmark run."""
import json
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]

def main():
    out = ROOT/'artifacts/final_model'
    runs = out/('runs_regraded.jsonl' if (out/'runs_regraded.jsonl').exists() else 'runs.jsonl')
    rows = [json.loads(l) for l in runs.read_text().splitlines()]
    summary = json.loads((out/'summary.json').read_text()); manifest = json.loads((out/'manifest.json').read_text())
    cases = {json.loads(l)['id']: json.loads(l) for l in (ROOT/'evaluation/data/final_tasks.jsonl').read_text().splitlines()}
    def run(r):
        events = [e.get('tool') or e.get('action') for e in r['trace'] if e.get('action') in ('tool_call', 'model_response')]
        return {'passed': r['passed'], 'seconds': round(r['seconds'], 2), 'turns': r['turns'], 'tokens': r['tokens'],
                'issues': r['issues'][:3], 'events': [x for x in events if x][:12]}
    tasks = []
    for tid, c in cases.items():
        g = {s: sorted((r for r in rows if r['id'] == tid and r['system'] == s), key=lambda r: r['trial']) for s in ('baseline', 'agent')}
        tasks.append({'id': tid, 'family': c['family'], 'question': c['input']['message'] or '(form submission)',
                      'baseline': [run(r) for r in g['baseline']], 'agent': [run(r) for r in g['agent']]})
    metrics = [{'system': s, 'runs': str(v['trials']), **{k: str(v[k]) for k in ('accuracy','avg_turns','avg_seconds','p95_seconds','avg_tokens','pass_at_3','pass_all_3')}}
               for s, v in summary.items() if s in ('baseline', 'agent')]
    data = {'model': manifest['model'], 'metrics': metrics, 'tasks': tasks,
            'scope': f"{manifest['model']} on the final 200-task benchmark (free-text chat, about a quarter in Chinese) with frozen synthetic Seattle venue data. "
                     f"Each system ran {manifest['repeats']} times per task: {summary['agent']['trials']} trials each. Baseline = one direct model call; agent = model plus tools in a loop."}
    (ROOT/'static/evaluation-data.json').write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')))
    print(len(tasks), 'tasks;', {m['system']: m['accuracy'] for m in metrics})

if __name__ == '__main__': main()
