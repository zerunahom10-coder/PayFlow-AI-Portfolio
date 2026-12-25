const $ = id => document.getElementById(id);
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const cash = v => new Intl.NumberFormat('en-US', {style:'currency', currency:'USD'}).format(v / 100);
const short = v => esc(String(v).slice(0,8));
const tag = (v, cls='') => '<span class="tag '+cls+'">'+esc(v)+'</span>';
const table = (heads, rows) => rows.length ? '<table><thead><tr>'+heads.map(h=>'<th>'+esc(h)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('')+'</tbody></table>' : '<p class="empty">No records yet.</p>';
const decisionClass = d => d==='approved'?'good':d==='review'?'warn':'bad';
const decisionText = d => ({approved:'Approved',review:'Review required',blocked:'Blocked',rejected:'Rejected',cancelled:'Cancelled'}[d] || d);
const percent = v => (v*100).toFixed(1)+'%';
const date = t => esc(new Date(t*1000).toLocaleString());
const body = () => ({source:$('source').value,destination:$('destination').value,amount_cents:Math.round(Number($('amount').value)*100)});
let user=null,audits=[],reviews=[],revision=0,busy=false,registering=false,refreshing=false;

async function api(path, method='GET', data, extra={}) {
  const context=user;
  const r=await fetch(path,{method,credentials:'same-origin',headers:{'Content-Type':'application/json',...(context?{'X-CSRF-Token':context.csrf}:{}),...extra},...(data?{body:JSON.stringify(data)}:{})});
  const d=await r.json().catch(()=>({detail:'Request failed ('+r.status+')'}));
  if(r.status===401&&context&&context===user&&!path.includes('/api/auth/login')) showAuth('Your session ended. Please sign in.');
  if(!r.ok) throw Error(typeof d.detail==='string'?d.detail:'Request failed: '+r.status);
  return d;
}
function message(s,error=false){
  for(const id of ['notice','globalNotice']){const el=$(id);el.textContent=s;el.className='notice'+(id==='globalNotice'?' global-notice':'')+(error?' error':'');}
}
function authMessage(s,error=false){$('authNotice').textContent=s;$('authNotice').className='notice'+(error?' error':'')}
function authMode(create){
  registering=create;$('loginMode').classList.toggle('active',!create);$('registerMode').classList.toggle('active',create);
  $('authTitle').textContent=create?'Create your workspace':'Welcome back';
  $('authSubtitle').textContent=create?'Create an owner account, or join as an invited reviewer.':'Sign in to your workspace.';
  $('password').autocomplete=create?'new-password':'current-password';$('password').minLength=create?12:1;
  $('inviteField').hidden=!create;$('authSubmit').textContent=create?'Create account':'Sign in';
  authMessage('');
}
function showAuth(note=''){
  user=null;audits=[];reviews=[];revision++;busy=false;refreshing=false;
  $('dashboardShell').hidden=true;$('authScreen').hidden=false;
  $('password').value='';$('inviteInput').value='';$('inviteOutput').hidden=true;$('inviteCode').value='';
  for(const id of ['stats','accounts','transfers','eventsTable','ledgerTable','riskTable','reviewsTable','membersTable','modelMetrics','decisionCounts'])$(id).innerHTML='';
  $('source').innerHTML='';$('destination').innerHTML='';$('riskResult').innerHTML='<p class="empty">Select a transfer and analyze risk.</p>';
  message('');authMode(false);authMessage(note,!!note);
}
function showDashboard(session){
  user=session;$('authScreen').hidden=true;$('dashboardShell').hidden=false;$('password').value='';$('inviteInput').value='';
  $('userBadge').textContent=session.username+' · '+session.role;
  document.querySelectorAll('.owner-only').forEach(el=>el.hidden=session.role!=='owner');
  $('risk').classList.toggle('reviewer-layout',session.role==='reviewer');
  $('riskResult').innerHTML='<p class="empty">'+(session.role==='owner'?'Select a transfer and click Analyze risk. No money moves during a preview.':'Open a risk decision or pending review to see its explanation.')+'</p>';
  newKey();message('');refresh();if(session.role==='owner')loadMembers();
}
function metric(label,v){return '<div class="metric"><small>'+esc(label)+'</small><strong>'+esc(v)+'</strong></div>'}
function setBusy(value){busy=value;['source','destination','amount','idem','preview','newkey'].forEach(id=>$(id).disabled=value);$('form').querySelector('[type=submit]').disabled=value;document.querySelectorAll('.scenario').forEach(b=>b.disabled=value)}
function clearRisk(){revision++;$('riskResult').innerHTML='<p class="empty">Click Analyze risk for the updated transfer.</p>';}
function showRisk(r,label){
  if(!r){$('riskResult').innerHTML='<p class="empty">This transfer predates the AI upgrade and has no model assessment.</p>';return}
  const cls=decisionClass(r.decision), factors=r.factors;
  $('riskResult').innerHTML=
    '<div class="risk-context">'+esc(label)+'</div>'+
    '<div class="score-row"><div><span class="score '+cls+'">'+r.score.toFixed(2)+'</span><span class="score-unit"> / 100</span></div>'+tag(decisionText(r.decision),cls)+'</div>'+
    '<div class="risk-track" role="meter" aria-label="Model risk score" aria-valuemin="0" aria-valuemax="100" aria-valuenow="'+r.score.toFixed(2)+'"><span class="risk-marker" style="left:'+Math.max(1,Math.min(99,r.score))+'%"></span></div>'+
    '<div class="risk-scale"><span>0</span><span>45</span><span>80</span><span>100</span></div>'+
    '<h3>Why this score?</h3><div class="factor-list">'+factors.map(f=>'<div class="factor"><div><strong>'+esc(f.label)+'</strong><small>'+esc(f.value)+'</small></div><div class="importance"><div class="factor-track"><div class="factor-fill" style="width:'+Math.min(100,Math.abs(f.log_odds_contribution)/5*100)+'%"></div></div><span>'+ (f.log_odds_contribution>=0?'+':'')+f.log_odds_contribution.toFixed(2)+'</span></div></div>').join('')+'</div>'+
    '<p class="hint">Exact learned contributions in log-odds units, not percentages; larger positive values increase predicted risk.</p>';
}
function renderModel(model){
  const m=model.metrics;$('modelVersion').textContent=model.version;
  $('modelMetrics').innerHTML=[['ROC AUC',m.roc_auc.toFixed(3)],['Precision',percent(m.precision)],['Recall',percent(m.recall)],['F1 score',m.f1.toFixed(3)],['Training examples',m.training_samples.toLocaleString()],['Test examples',m.test_samples.toLocaleString()]].map(([l,v])=>'<div><small>'+esc(l)+'</small><strong>'+esc(v)+'</strong></div>').join('');
}
function showAudit(a,label){
  showRisk(a.details,label+' • '+cash(a.amount)+' • '+a.source+' → '+a.destination+(a.resolution?' • '+decisionText(a.resolution)+' by '+a.actor:''));
  $('risk').scrollIntoView({behavior:'smooth',block:'start'});
}
async function refresh(){
  if(!user||refreshing)return;
  const context=user;refreshing=true;
  try{
    const d=await api('/api/dashboard'),m=d.metrics;
    if(context!==user)return;
    $('connection').textContent='● API connected';
    $('deliver').parentElement.hidden=!d.demo_actions||user.role!=='owner';
    $('stats').innerHTML=metric('Total volume',cash(m.volume))+metric('Transfers',m.payments)+metric('Pending reviews',d.open_reviews)+metric('Ledger integrity',m.balanced?'Balanced':'Check required');
    $('accounts').innerHTML=d.accounts.map(a=>'<div class="account"><small>'+esc(a.id)+'</small><div>'+esc(a.name)+'</div><strong>'+cash(a.balance)+'</strong></div>').join('');
    for(const id of ['source','destination']){const el=$(id);if(!el.options.length){el.innerHTML=d.accounts.map(a=>'<option value="'+esc(a.id)+'">'+esc(a.name)+'</option>').join('');if(id==='destination')el.selectedIndex=1;}}
    $('transfers').innerHTML=table(['Transfer','From','To','Amount','Recorded'],d.transfers.map(t=>[short(t.id),esc(t.source),esc(t.destination),cash(t.amount),date(t.created)]));
    $('eventsTable').innerHTML=table(['Event','State','Attempts','Action'],d.events.map(e=>[short(e.id),tag(e.state,e.state==='delivered'?'good':e.state==='dead'?'bad':'warn'),esc(e.attempts),e.state==='dead'&&user.role==='owner'?'<button class="secondary replay" data-id="'+esc(e.id)+'">Replay</button>':'—']));
    $('ledgerTable').innerHTML=table(['Transfer','Account','Entry'],d.ledger.map(l=>[short(l.transfer_id),esc(l.account_id),cash(l.delta)]));
    document.querySelectorAll('.replay').forEach(b=>b.onclick=()=>action('/api/events/'+encodeURIComponent(b.dataset.id)+'/replay'));
    audits=d.risk_assessments;reviews=d.reviews;
    $('decisionCounts').innerHTML=['approved','review','blocked'].map(s=>tag(decisionText(s)+': '+d.risk_counts[s],decisionClass(s))).join('');
    $('riskTable').innerHTML=table(['Request','From → To','Amount','Risk / 100','AI decision','Resolution','Payment ID','Recorded','Details'],audits.map((r,i)=>[short(r.id),esc(r.source+' → '+r.destination),cash(r.amount),r.score.toFixed(2),tag(decisionText(r.decision),decisionClass(r.decision)),r.resolution?tag(decisionText(r.resolution),r.resolution==='approved'?'good':'bad')+' '+esc(r.actor):'—',r.transfer_id?short(r.transfer_id):'Not sent',date(r.created),'<button class="secondary audit" data-index="'+i+'">View</button>']));
    document.querySelectorAll('.audit').forEach(b=>b.onclick=()=>{const a=audits[Number(b.dataset.index)];if(a)showAudit(a,'Recorded decision')});
    $('reviewCount').textContent=d.open_reviews+' pending';
    $('reviewsTable').innerHTML=table(['Request','From → To','Amount','Risk','Created','Actions'],reviews.map((r,i)=>[short(r.id),esc(r.source+' → '+r.destination),cash(r.amount),tag(r.score.toFixed(2)+' / 100','warn'),date(r.created),'<div class="actions"><button class="secondary review-view" data-index="'+i+'">Explain</button>'+(user.role==='reviewer'?'<button class="resolve" data-id="'+esc(r.id)+'" data-action="approved">Approve</button><button class="danger-button resolve" data-id="'+esc(r.id)+'" data-action="rejected">Reject</button>':'<button class="secondary resolve" data-id="'+esc(r.id)+'" data-action="cancelled">Cancel</button>')+'</div>']));
    document.querySelectorAll('.review-view').forEach(b=>b.onclick=()=>{const a=reviews[Number(b.dataset.index)];if(a)showAudit(a,'Pending review')});
    document.querySelectorAll('.resolve').forEach(b=>b.onclick=()=>resolveReview(b));
    renderModel(d.model);
  }catch(e){if(context===user){$('connection').textContent='Disconnected';message(e.message,true)}}finally{if(context===user)refreshing=false}
}
async function resolveReview(button){
  const context=user,actionValue=button.dataset.action;
  const promptText=actionValue==='approved'?'Approve this fictional payment after the server checks balance and AI risk again?':actionValue==='rejected'?'Reject this pending payment?':'Cancel this pending payment?';
  if(!confirm(promptText))return;
  button.disabled=true;
  try{
    const r=await api('/api/reviews/'+encodeURIComponent(button.dataset.id)+'/resolve','POST',{action:actionValue});
    if(context!==user)return;
    message('Review '+r.resolution.resolution+(r.transfer_id?' — payment recorded.':' — no money moved.')+(r.replayed?' Original resolution returned.':''));
    await refresh();
  }catch(e){if(context===user)message(e.message,true)}finally{button.disabled=false}
}
async function loadMembers(){
  const context=user;if(!context||context.role!=='owner')return;
  try{
    const m=await api('/api/workspace/members');if(context!==user)return;
    $('membersTable').innerHTML=table(['Username','Role','Status','Action'],m.map(a=>[esc(a.username),esc(a.role),tag(a.enabled?'Active':'Revoked',a.enabled?'good':'bad'),a.role==='reviewer'&&a.enabled?'<button class="secondary revoke-member" data-id="'+esc(a.id)+'">Revoke access</button>':'—']));
    document.querySelectorAll('.revoke-member').forEach(b=>b.onclick=async()=>{if(!confirm('Revoke this reviewer’s access?'))return;try{await api('/api/workspace/members/'+encodeURIComponent(b.dataset.id)+'/revoke','POST');message('Reviewer access revoked.');await loadMembers()}catch(e){message(e.message,true)}});
  }catch(e){if(context===user)message(e.message,true)}
}
async function action(path){try{const r=await api(path,'POST');message(r.processed===false?'No due event. Retry after its backoff.':'Action completed');await refresh()}catch(e){message(e.message,true)}}
const newKey=()=>{$('idem').value=crypto.randomUUID()};
$('loginMode').onclick=()=>authMode(false);$('registerMode').onclick=()=>authMode(true);
$('authForm').onsubmit=async e=>{
  e.preventDefault();const b=$('authSubmit');b.disabled=true;
  try{
    const payload={username:$('username').value,password:$('password').value};
    if(registering&&$('inviteInput').value.trim())payload.invite=$('inviteInput').value.trim();
    const r=await api(registering?'/api/auth/register':'/api/auth/login','POST',payload);
    showDashboard(r);
  }catch(err){authMessage(err.message,true)}finally{b.disabled=false}
};
$('logout').onclick=async()=>{try{await api('/api/auth/logout','POST');showAuth('Signed out.')}catch(e){message(e.message,true)}};
$('inviteReviewer').onclick=async()=>{try{const r=await api('/api/workspace/invite','POST');$('inviteCode').value=r.invite;$('inviteOutput').hidden=false;message('Invitation created. Share it only with your trusted reviewer.');await loadMembers()}catch(e){message(e.message,true)}};
$('copyInvite').onclick=async()=>{try{await navigator.clipboard.writeText($('inviteCode').value);message('Invitation copied.')}catch(e){$('inviteCode').select();message('Select and copy the invitation code.')}};
$('newkey').onclick=newKey;$('refresh').onclick=()=>{refresh();loadMembers()};$('deliver').onclick=()=>action('/api/demo/worker');$('fail').onclick=()=>action('/api/demo/worker?fail=true');
['source','destination','amount'].forEach(id=>$(id).addEventListener('input',clearRisk));
document.querySelectorAll('.scenario').forEach(b=>b.onclick=()=>{if(busy||!$('source').options.length)return;$('source').value=b.dataset.source;$('destination').value=b.dataset.destination;$('amount').value=b.dataset.amount;newKey();clearRisk();message('Scenario loaded. Analyze risk or submit.');});
$('preview').onclick=async()=>{
  if(busy||!$('form').reportValidity())return;
  const context=user,payload=body(),v=++revision;setBusy(true);
  try{const r=await api('/api/risk/preview','POST',payload);if(context===user&&v===revision){showRisk(r,'Preview • '+cash(payload.amount_cents)+' • No funds moved');message('Preview complete. Final risk is rechecked on submission.')}}catch(e){if(context===user)message(e.message,true)}finally{setBusy(false)}
};
$('form').onsubmit=async e=>{
  e.preventDefault();if(busy)return;const context=user,payload=body(),key=$('idem').value;++revision;setBusy(true);
  try{
    const r=await api('/api/transfers','POST',payload,{'Idempotency-Key':key});
    if(context!==user)return;
    showRisk(r.risk,(r.replayed?'Replayed decision':'Recorded decision')+' • '+cash(payload.amount_cents));
    const prefix=r.replayed?'Original decision returned. ':'';
    message(prefix+(r.transfer_id?(r.replayed?'Payment already recorded.':'Transfer recorded.'):r.resolution?'Review '+r.resolution.resolution+' — no money moved.':r.decision==='review'?'Queued for independent review — no money moved.':'Blocked by risk policy — no money moved.'),r.decision==='blocked');
    await refresh();
  }catch(err){if(context===user)message(err.message,true)}finally{setBusy(false)}
};
(async()=>{try{showDashboard(await api('/api/auth/session'))}catch(e){showAuth()}})();
setInterval(refresh,6000);
setInterval(loadMembers,20000);
