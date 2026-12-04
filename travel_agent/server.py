"""Web server, background jobs and plan storage."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import threading
import time
import uuid
import secrets
import re
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from .storage import Store
from .export import markdown, calendar

ROOT = Path(__file__).resolve().parents[1]

def load_env():
    path = ROOT / '.env'
    if path.exists():
        for line in path.read_text().splitlines():
            key, sep, val = line.strip().partition('=')
            if sep and key and not key.startswith('#'):
                os.environ.setdefault(key, val.strip().strip('"').strip("'"))

class Application:
    def __init__(self, database=None):
        self.store = Store(database or os.environ.get('CITYTRIP_DB') or ROOT / 'data' / 'plans.sqlite')
        self.jobs = {}
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(max_workers=2)

    def submit(self, payload, owner='local'):
        from .models import validate_request
        if not isinstance(payload, dict):
            raise ValueError('Payload must be a JSON object')
        parent = payload.get('previous_id')
        previous = self.store.get(parent, owner) if parent else None
        incoming = payload.get('request', {})
        if previous and payload.get('message') is not None:
            patch = payload.get('request_patch')
            if patch is None:
                patch = {'locked_stops':incoming['locked_stops']} if isinstance(incoming,dict) and 'locked_stops' in incoming else {}
            if not isinstance(patch, dict) or set(patch) - set(previous['plan']['request']):
                raise ValueError('Invalid explicit form changes.')
            incoming = {**previous['plan']['request'], **patch}
        req = validate_request(incoming)
        mode = payload.get('mode', 'fixture')
        strategy = payload.get('strategy', 'plan_repair')
        system = payload.get('system', 'agent')
        if system not in ('agent','baseline') or (system == 'baseline' and mode != 'model'):
            raise ValueError('The one-call baseline runs only with "OpenAI with sample evidence".')
        if mode not in ('fixture','model','live') or strategy not in ('fixed','react','plan_repair','no_feedback'):
            raise ValueError('Unsupported mode or strategy')
        if mode == 'live':
            from .tools import capabilities
            caps = capabilities()
            if not caps.get('live_ready'):
                raise ValueError('Live mode requires OPENAI_API_KEY, TAVILY_API_KEY and ORS_API_KEY in local .env. No keys are entered in the browser.')
        if mode == 'model' and not os.environ.get('OPENAI_API_KEY'):
            raise ValueError('Model mode requires OPENAI_API_KEY on the server.')
        if previous and previous['plan'].get('mode') != mode:
            raise ValueError('A revision must use the same data mode as its parent.')
        ident = uuid.uuid4().hex
        with self.lock:
            if sum(j['status']=='running' for j in self.jobs.values()) >= 2:
                raise ValueError('Two jobs are already running. Wait for completion.')
            # Bound local job memory; saved plans remain in SQLite.
            for old in list(self.jobs)[:-50]:
                if self.jobs[old]['status'] != 'running': self.jobs.pop(old)
            self.jobs[ident] = dict(status='running', trace=[], started_at=time.time(), owner=owner)
        self.pool.submit(self.run, ident, req, mode, strategy, previous, owner, payload.get('message'), system)
        return ident

    def run(self, ident, req, mode, strategy, previous, owner='local', message=None, system='agent'):
        def emit(event):
            with self.lock: self.jobs[ident]['trace'].append(event)
        from .tools import RunBudget
        meter = RunBudget(max_model_calls=10, seconds=240, emit=emit)
        try:
            from .planner import plan_trip, validate_plan
            chat_metrics = {}
            if message is not None and mode != 'model':
                from .conversation import interpret
                answer = interpret(message, req,
                    live=mode in ('model','live'), previous=previous['plan'] if previous else None, budget=meter)
                chat_metrics = meter.metrics()
                if answer['action'] != 'plan':
                    answer['metrics'] = meter.metrics()
                    answer['trace'] = meter.trace
                    with self.lock: self.jobs[ident].update(status='complete', result=answer)
                    return
                req = answer['request']
            emit({'stage':'research', 'message':'Loading synthetic fixtures' if mode in ('fixture','model') else 'Researching public sources'})
            if mode == 'model':
                from .workflow import frozen_response
                plan, world = frozen_response(req, message=message, previous=previous['plan'] if previous else None, budget=meter, system=system)
                if plan.get('action'):
                    with self.lock: self.jobs[ident].update(status='complete',result=plan)
                    return
                req = plan['request']
            elif mode == 'fixture':
                from .fixtures import fixture_world
                world = fixture_world(req)
            else:
                from .tools import collect_live_world
                world = collect_live_world(req, emit=emit)
            emit({'stage':'plan', 'message':'Scheduling visits and checking constraints'})
            if mode != 'model':
                plan = plan_trip(req, world, strategy=strategy, previous=previous['plan'] if previous else None)
            plan['mode'] = mode
            plan['strategy'] = strategy
            if mode == 'live' and plan['issues'] and strategy == 'plan_repair':
                from .tools import refine_live_world, IntegrationError
                try:
                    emit({'stage':'repair', 'message':'Re-researching from constraint feedback, within original research budget'})
                    world = refine_live_world(req, world, plan['issues'], emit)
                    plan = plan_trip(req, world, strategy=strategy, previous=previous['plan'] if previous else None)
                except IntegrationError as exc:
                    plan['warnings'].append(str(exc))
            plan['mode'] = mode
            plan['issues'] = list(dict.fromkeys(plan.get('issues', []) + validate_plan(req, world, plan)))
            if system == 'baseline':
                plan['system'] = 'baseline'
                if plan['issues']: plan['status'] = 'failed_checks'
            plan['world_notes'] = list(dict.fromkeys(world.get('warnings', []) + plan.get('warnings', [])))
            chat_metrics = meter.metrics()
            plan['metrics'] = dict(world.get('metrics', {}))
            for key in ('model_calls','input_tokens','output_tokens','external_requests'):
                plan['metrics'][key] = plan['metrics'].get(key,0) + chat_metrics.get(key,0)
            plan['conversation'] = ((previous['plan'].get('conversation', []) if previous else []) +
                ([{'user':message,'response':'Request updated and plan validated.'}] if message else []))[-8:]
            plan['request'] = req
            plan['elapsed_seconds'] = round(time.time()-self.jobs[ident]['started_at'],3)
            if mode == 'live' and plan['status'] == 'feasible':
                # LLM extraction is evidence-backed but not independently human-verified.
                plan['status'] = 'conditional'
            venues = {v.get('id'): v for v in world.get('venues', []) if isinstance(v, dict)}
            for day in plan.get('days') if isinstance(plan.get('days'), list) else []:
                for stop in day.get('stops', []) if isinstance(day, dict) else []:
                    v = venues.get(stop.get('venue_id')) if isinstance(stop, dict) else None
                    if v: stop['evidence'] = {k: v[k] for k in ('open','close','price_per_person','indoor','source_url','evidence_status') if k in v}
            parent_id = previous['plan']['id'] if previous else None
            if previous:
                old = {(d['date'],s['venue_id'],s['start']) for d in previous['plan']['days'] for s in d['stops']}
                new = {(d['date'],s['venue_id'],s['start']) for d in plan['days'] for s in d['stops']}
                plan['changes'] = {'removed': sorted(old-new), 'added': sorted(new-old), 'unchanged':len(old&new)}
            plan['research_trace'] = self.jobs[ident]['trace']
            self.store.save(plan, world, parent_id, owner)
            emit({'stage':'complete','message':'Plan saved with evidence and validation results'})
            with self.lock: self.jobs[ident].update(status='complete', result=plan)
        except Exception as exc:
            # Tool errors are already sanitized. Avoid raw network tracebacks and keys.
            message = str(exc)
            for key in ('OPENAI_API_KEY','TAVILY_API_KEY','ORS_API_KEY'):
                if os.environ.get(key): message = message.replace(os.environ[key], '[redacted]')
            with self.lock: self.jobs[ident].update(status='failed', error=message[:1200], metrics=meter.metrics())

def handler(app):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args): pass
        def session(self):
            if hasattr(self, '_owner'): return self._owner
            cookie = SimpleCookie()
            try: cookie.load(self.headers.get('Cookie',''))
            except Exception: pass
            value = cookie.get('citytrip_session')
            value = value.value if value else ''
            self._new_session = not bool(re.fullmatch(r'[a-f0-9]{64}',value))
            self._owner = secrets.token_hex(32) if self._new_session else value
            return self._owner
        def send(self, code, data, mime='application/json; charset=utf-8', filename=None):
            body = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode() if mime.startswith('application/json') else data.encode()
            self.send_response(code)
            self.send_header('Content-Type',mime)
            self.send_header('Content-Length',str(len(body)))
            self.send_header('Cache-Control','no-store')
            owner = self.session()
            if self._new_session:
                self.send_header('Set-Cookie',f'citytrip_session={owner}; HttpOnly; SameSite=Strict; Path=/' + ('; Secure' if os.environ.get('PUBLIC_ORIGIN','').startswith('https://') else ''))
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'")
            if filename: self.send_header('Content-Disposition',f'attachment; filename="{filename}"')
            self.end_headers(); self.wfile.write(body)
        def allowed(self):
            hosts = {f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'}
            if os.environ.get('PUBLIC_ORIGIN'): hosts.add(urlparse(os.environ['PUBLIC_ORIGIN']).netloc)
            return self.headers.get('Host') in hosts
        def do_GET(self):
            path = urlparse(self.path).path
            if path == '/health': return self.send(200,{'status':'ok'})  # platform health checks use internal host names
            if not self.allowed(): return self.send(403,{'error':'Loopback host required'})
            try:
                if path == '/api/config':
                    from .models import default_request
                    from .tools import capabilities
                    return self.send(200,{'defaults':default_request(), 'capabilities':capabilities()})
                if path == '/health': return self.send(200,{'status':'ok'})
                if path == '/api/history': return self.send(200,app.store.history(self.session()))
                if path.startswith('/api/jobs/'):
                    with app.lock: job = dict(app.jobs[path.split('/')[-1]])
                    if job.pop('owner',None) != self.session(): raise KeyError('Job not found')
                    return self.send(200,job)
                if path.startswith('/api/plans/'):
                    parts = path.strip('/').split('/')
                    plan = app.store.get(parts[2],self.session())['plan']
                    if len(parts)==4:
                        ext = parts[3]
                        if ext=='md': return self.send(200,markdown(plan),'text/markdown; charset=utf-8','citytrip.md')
                        if ext=='ics': return self.send(200,calendar(plan),'text/calendar; charset=utf-8','citytrip.ics')
                        if ext=='json': return self.send(200,plan,filename='citytrip.json')
                    return self.send(200,plan)
                assets = {'/evaluation':'evaluation.html', '/evaluation.js':'evaluation.js', '/evaluation-data.json':'evaluation-data.json', '/':'index.html','/app.js':'app.js','/style.css':'style.css'}
                if path not in assets: return self.send(404,{'error':'Not found'})
                mime={'/evaluation':'text/html; charset=utf-8','/evaluation.js':'text/javascript; charset=utf-8','/evaluation-data.json':'application/json','/':'text/html; charset=utf-8','/app.js':'text/javascript; charset=utf-8','/style.css':'text/css; charset=utf-8'}[path]
                return self.send(200,(ROOT/'static'/assets[path]).read_bytes(),mime)
            except KeyError: return self.send(404,{'error':'Not found'})
        def do_POST(self):
            origins = {'', f'http://127.0.0.1:{self.server.server_port}',f'http://localhost:{self.server.server_port}',os.environ.get('PUBLIC_ORIGIN','')}
            if not self.allowed() or self.headers.get('Origin','') not in origins:
                return self.send(403,{'error':'Cross-origin requests are blocked'})
            if self.headers.get('Content-Type','').split(';')[0] != 'application/json': return self.send(415,{'error':'JSON required'})
            try:
                size = int(self.headers.get('Content-Length',0))
                if not 0<size<=65536: raise ValueError('Invalid body size')
                payload = json.loads(self.rfile.read(size))
                if self.path != '/api/jobs': return self.send(404,{'error':'Not found'})
                access = os.environ.get('DEMO_ACCESS_CODE')
                if os.environ.get('PUBLIC_ORIGIN') and isinstance(payload,dict) and payload.get('mode') in ('live','model'):
                    if not access or not secrets.compare_digest(str(payload.get('access_code','')),access):
                        return self.send(403,{'error':'Cloud live mode requires the classroom access code.'})
                return self.send(202,{'job_id':app.submit(payload,self.session())})
            except (ValueError,TypeError,KeyError) as exc: return self.send(400,{'error':str(exc)})
    return Handler

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--port',type=int,default=int(os.environ.get('PORT',8765))); parser.add_argument('--host',default='127.0.0.1'); args=parser.parse_args()
    load_env(); app=Application()
    http=ThreadingHTTPServer((args.host,args.port),handler(app))
    print(f'CityTrip ready at http://127.0.0.1:{args.port}',flush=True)
    try: http.serve_forever()
    except KeyboardInterrupt: pass
    finally: http.server_close(); app.pool.shutdown(wait=False)

if __name__=='__main__': main()
