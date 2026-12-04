const get = id => document.getElementById(id);
const el = (tag, text) => {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  return element;
};
const percent = n => (100 * n).toFixed(1) + '%';
const decimal = n => Number(n).toLocaleString('en-US', { maximumFractionDigits: 2 });
const outcome = run => run.passed ? 'Pass' : 'Fail';
function drawMetrics(metrics) {
  const baseline = metrics.find(m => m.system === 'baseline');
  const agent = metrics.find(m => m.system === 'agent');
  for (const [key,label,format] of [
    ['runs','Recorded trials', decimal], ['accuracy','Accuracy',percent],
    ['avg_turns','Mean model calls',decimal], ['avg_seconds','Mean latency (s)',decimal],
    ['p95_seconds','p95 latency (s)',decimal], ['avg_tokens','Mean tokens',decimal],
    ['pass_at_3','Pass@3 · at least one pass',percent], ['pass_all_3','Pass^3 · all three pass',percent]
  ]) {
    const row = el('tr');
    const head = el('th', label); head.scope = 'row';
    row.append(head,el('td',format(baseline[key])),el('td',format(agent[key])));
    get('metrics').append(row);
  }
}
function taskRow(task) {
  const row = el('details');
  const title = el('summary', task.id + '   ·   Baseline: ' + task.baseline.map(outcome).join(' / ') + '   ·   Agent: ' + task.agent.map(outcome).join(' / '));
  row.append(title, el('p',task.question));
  [...task.baseline,...task.agent].forEach((run,i) => {
    const detail = el('details');
    detail.append(el('summary',(i < 3 ? 'Baseline trial '+(i+1) : 'Agent trial '+(i-2))+' · '+outcome(run)+' · '+run.seconds+' s'));
    detail.append(el('p',run.turns+' model calls · '+decimal(run.tokens)+' tokens'));
    if (run.issues.length) detail.append(el('p',run.issues.join(' · ')));
    detail.append(el('pre',run.events.join('\n')));
    row.append(detail);
  });
  return row;
}
function drawHeadline(){const h=JSON.parse(get('headline-data').textContent);for(const r of h.rows){const row=el('tr');const th=el('th',r[0]);th.scope='row';row.append(th,...r.slice(1).map((v,i)=>{const td=el('td',v);if(i===2)td.className='agent';return td;}));get('headline').append(row);}get('headline-note').textContent=h.note;const box=get('failure');box.append(el('h3',h.failure.title));for(const [k,v] of h.failure.rows){const p=el('p');p.append(el('b',k+': '),v);box.append(p);}}
async function start(){
  try{drawHeadline();}catch(e){console.error(e);}
  const response = await fetch('/evaluation-data.json');
  if (!response.ok) throw Error('The recorded evaluation could not be loaded.');
  const data = await response.json();
  get('scope').textContent = data.scope || (data.model+' evaluation results.');
  drawMetrics(data.metrics);
  function filter(){
    const query = get('search').value.trim().toLowerCase();
    const mode = get('outcome').value;
    const shown = data.tasks.filter(t=>{
      const count=t.agent.filter(r=>r.passed).length;
      const baselineCount=t.baseline.filter(r=>r.passed).length;
      return (mode==='all' || mode==='mixed' && count>0 && count<3 || mode==='baseline_mixed' && baselineCount>0 && baselineCount<3 || mode==='failed' && count<3 || mode==='baseline' && baselineCount<3)
        && (t.id+' '+t.family+' '+t.question).toLowerCase().includes(query);
    });
    get('matches').textContent = shown.length+' of '+data.tasks.length+' tasks';
    get('trials').replaceChildren(...shown.map(taskRow));
  }
  get('outcome').onchange=filter; get('search').oninput=filter; filter();
}
start().catch(e=>{get('scope').textContent=e.message;});
