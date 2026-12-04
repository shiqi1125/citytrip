"""Against a running loopback server: python3 tests/http_smoke.py"""
import http.cookiejar,json,time,urllib.request,urllib.error
BASE='http://127.0.0.1:8765'
def client():return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
a,b=client(),client()
def call(c,path,body=None,headers=None):
    h={'Content-Type':'application/json',**(headers or {})}
    req=urllib.request.Request(BASE+path,data=json.dumps(body).encode() if body is not None else None,headers=h)
    with c.open(req,timeout=10) as r:return r.status,r.headers,r.read()
_,_,raw=call(a,'/api/config');config=json.loads(raw)
_,_,raw=call(a,'/api/jobs',{'request':config['defaults'],'message':'2 天，2 人，预算 300，博物馆'})
jid=json.loads(raw)['job_id']
for i in range(100):
    _,_,raw=call(a,'/api/jobs/'+jid);j=json.loads(raw)
    if j['status']!='running':break
    time.sleep(.05)
assert j['status']=='complete',j
p=j['result'];assert not p['issues'];pid=p['id']
for ext in ['json','md','ics']:
    status,headers,raw=call(a,f'/api/plans/{pid}/{ext}')
    assert status==200 and raw and 'attachment' in headers['Content-Disposition']
for path in [f'/api/plans/{pid}',f'/api/jobs/{jid}']:
    try:call(b,path);raise AssertionError('Cross-session data exposed')
    except urllib.error.HTTPError as e:assert e.code==404
try:call(a,'/api/jobs',{}, {'Origin':'https://evil.invalid'});raise AssertionError('CSRF allowed')
except urllib.error.HTTPError as e:assert e.code==403
try:call(a,'/api/jobs',[]);raise AssertionError('Invalid payload accepted')
except urllib.error.HTTPError as e:assert e.code==400
print('PASS: HTTP planning, JSON/Markdown/ICS exports, cross-session plan/job isolation, cross-origin rejection, invalid payload handling.')
