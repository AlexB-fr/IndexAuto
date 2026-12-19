/* Copyright 2024-2026 AlexB-fr
   SPDX-License-Identifier: Apache-2.0
   Original source: https://github.com/AlexB-fr/IndexAuto */
let allUrls = []; let filterOn = false; let serverOk = true; let lastLoad = 0; let dailyLimit = 12;
let domains = []; let currentDomainId = null; let currentDomain = null; let saEmail = '';
const $=id=>document.getElementById(id);
const fmt = d => { if(!d) return ''; const dt=new Date(d); return isNaN(dt) ? String(d) : dt.toLocaleString('fr-FR',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'}); };
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const isPriorityActive = u => Number(u.priority) > 0 && u.last_status !== 'INDEXED';
const CB = (msg,cls) => { const b=$('connBar'); b.textContent=msg; b.className=cls; b.style.display='block'; };
const hideCB = () => { $('connBar').style.display='none'; };
const HF = async(url,opt) => {  // fetch with timeout + error handling
 const c = new AbortController(); const t = setTimeout(()=>c.abort(), 15000);
 try { const r=await fetch(url,{...opt,signal:c.signal}); clearTimeout(t); return r; }
 catch(e){ clearTimeout(t); throw e; }
};
const domainQuery = () => currentDomainId ? '?domain_id='+encodeURIComponent(currentDomainId) : '';
const domainProp = () => (currentDomain && currentDomain.gsc_property) || '';

function showTab(name){
 document.querySelectorAll('.tab').forEach((t,i)=>t.className=i==0&&name=='urls'||i==1&&name=='audit'?'tab active':'tab');
 $('tab-urls').style.display=name=='urls'?'block':'none';
 $('tab-audit').style.display=name=='audit'?'block':'none';
}

async function loadDomains(){
 try{
  const r=await HF('/api/domains'); const d=await r.json();
  if(d.error) throw new Error(d.error);
  domains=d.domains||[]; saEmail=d.service_account_email||'';
  const stored=Number(localStorage.getItem('indexauto.domain_id'));
  let selected=domains.some(x=>Number(x.id)===stored)?stored:Number(d.default_domain_id);
  if(!domains.some(x=>Number(x.id)===selected) && domains.length) selected=Number(domains[0].id);
  currentDomainId=domains.length?selected:null;
  const sel=$('domainSelect'); sel.innerHTML='';
  domains.forEach(x=>{
   const o=document.createElement('option');
   o.value=x.id; o.textContent=(x.label||x.host)+' — '+x.gsc_property;
   sel.appendChild(o);
  });
  if(currentDomainId) sel.value=String(currentDomainId);
  sel.disabled=!domains.length;
  updateDomainLabel();
 }catch(e){
  CB('Impossible de charger les domaines : '+e.message,'err');
 }
}

function updateDomainLabel(){
 currentDomain=domains.find(x=>Number(x.id)===Number(currentDomainId))||null;
 const el=$('domainLabel');
 if(!currentDomain){ el.textContent='Aucun domaine configuré'; return; }
 const parts=[currentDomain.gsc_property];
 if(currentDomain.url_count!==undefined) parts.push(currentDomain.url_count+' URLs');
 if(currentDomain.last_audit_at) parts.push('audit '+fmt(currentDomain.last_audit_at));
 el.textContent=parts.join(' · ');
}

async function loadUrls(){
 lastLoad=Date.now(); $('stats').textContent='Chargement...';
 try{
   const r=await HF('/api/urls'+domainQuery()); const d=await r.json();
  if(d.error)throw new Error(d.error);
  if(!serverOk){ serverOk=true; hideCB(); }
  if(d.domain){
   currentDomain=d.domain;
   const i=domains.findIndex(x=>Number(x.id)===Number(d.domain.id));
   if(i>=0) domains[i]={...domains[i],...d.domain}; else domains.push(d.domain);
   updateDomainLabel();
  }
  dailyLimit=Number(d.daily_limit)||12;
  allUrls=d.urls||[]; applyFilter();
  const idx=allUrls.filter(u=>u.last_status=='INDEXED').length;
  const nidx=allUrls.filter(u=>u.last_status=='NOT_INDEXED').length;
  const insp=allUrls.filter(u=>u.manual_inspected_at).length;
  const sub=allUrls.filter(u=>u.manual_submitted_at).length;
  const prio=allUrls.filter(isPriorityActive).length;
  const today=Number(d.submitted_today)||0;
  const pend=allUrls.length-idx-nidx;
  $('stats').innerHTML='<span class=stat-label>Total :</span> <span class=stat-val>'+allUrls.length+'</span>'+
   '<span class=stat-label>Indexés :</span> <span class="stat-val green">'+idx+'</span>'+
   '<span class=stat-label>Non indexés :</span> <span class="stat-val red">'+nidx+'</span>'+
   (pend?'<span class=stat-label>En attente :</span> <span class="stat-val blue">'+pend+'</span>':'')+
   '<span class=stat-label>Inspectés :</span> <span class=stat-val>'+insp+'</span>'+
   '<span class=stat-label>Demandés :</span> <span class=stat-val>'+sub+'</span>'+
   '<span class=stat-label>Prioritaires :</span> <span class="stat-val priority-count">'+prio+'</span>'+
   '<span class=stat-label>Aujourd\'hui :</span> <span class="stat-val'+(today>=dailyLimit?' green':' blue')+'">'+today+' / '+dailyLimit+'</span>';
 }catch(e){
  serverOk=false; CB('Serveur injoignable. Relance le serveur IndexAuto puis rafraîchis.','err');
  $('stats').textContent='❌ Serveur injoignable'; $('urlsList').innerHTML='';
 }
}

function applyFilter(){
 filterOn=$('filterNotIdx').checked;
 const onlyPriority=$('filterPriority').checked;
 const list=allUrls.filter(u=>{
  if(filterOn && u.last_status!='NOT_INDEXED') return false;
  if(onlyPriority && !isPriorityActive(u)) return false;
  return true;
 });
 list.sort((a,b)=>{
  const aa=isPriorityActive(a), bb=isPriorityActive(b);
  if(aa!==bb) return aa?-1:1;
  if(aa){
   const ga=Number(a.priority_group_rank)||0, gb=Number(b.priority_group_rank)||0;
   if(ga!==gb) return ga-gb;
   const ua=Number(a.priority_ordered)?(Number(a.priority_url_rank)||0):0;
   const ub=Number(b.priority_ordered)?(Number(b.priority_url_rank)||0):0;
   if(ua!==ub) return ua-ub;
  }
  return a.url.localeCompare(b.url);
 });
 render(list);
}

function render(list){
 const el=$('urlsList'); el.innerHTML='';
 if(!list.length){el.innerHTML='<div style="padding:20px;text-align:center;color:#999">Aucune URL</div>';return}
 list.forEach(item=>{
  const ok=item.last_status=='INDEXED';
  const nok=item.last_status=='NOT_INDEXED';
  const cls=ok?'ok':nok?'nok':'pending';
  const lbl=ok?'INDEXÉ':nok?'NON INDEXÉ':item.last_status||'EN ATTENTE';
  const u=item.url.replace(/"/g,'&quot;');
  const sd=fmt(item.manual_submitted_at);
  const id=fmt(item.manual_inspected_at);
  const activePriority=isPriorityActive(item);
  const gRank=Number(item.priority_group_rank)||1;
  const ordered=Number(item.priority_ordered)||0;
  const uRank=Number(item.priority_url_rank)||0;
  const prParts=[];
  if(item.priority_group_label) prParts.push('Groupe : '+item.priority_group_label);
  if(ordered && uRank) prParts.push('Position dans le groupe : '+uRank);
  else if(activePriority) prParts.push('Sans ordre dans le groupe');
  if(item.priority_reason) prParts.push(item.priority_reason);
  if(item.priority_source) prParts.push('Source : '+item.priority_source);
  if(item.priority_updated_at) prParts.push(fmt(item.priority_updated_at));
  const prLabel='★ P'+gRank+(ordered&&uRank?'.'+uRank:'');
  const prBadge=activePriority?'<span class="badge badge-priority" title="'+esc(prParts.join(' — ')||'URL prioritaire')+'">'+prLabel+'</span>':'';
   let actions;
   if(item.manual_submitted_at){
    actions='<button class="inspect-btn" data-url="'+u+'" data-act="reset">↺ Reset</button>'+
     '<span class="badge badge-ok" title="Demandé le '+sd+'">✓ Fait</span>';
   }else if(item.manual_inspected_at){
   actions='<button class="inspect-btn" data-url="'+u+'" data-act="submit">Fait</button>'+
    '<span class="badge badge-pending" title="Inspecté le '+id+'">Inspecté</span>';
  }else{
   actions='<button class="inspect-btn" data-url="'+u+'" data-act="inspect">Inspect</button>';
  }
  const div=document.createElement('div');div.className='url-item'+(activePriority?' priority':'');
  div.innerHTML='<span class="url-text" title="'+item.url+'">'+item.url+'</span>'+prBadge+
   '<span class="badge badge-'+cls+'">'+lbl+'</span>'+actions;
  el.appendChild(div);
 });
  el.querySelectorAll('[data-act="inspect"]').forEach(b=>b.addEventListener('click',async function(){
    const url=this.dataset.url; const btn=this; btn.textContent='...'; btn.disabled=true;
    const siteProp=domainProp();
    const fallback='https://search.google.com/search-console/inspect'+(siteProp?'?resource_id='+encodeURIComponent(siteProp):'');
    const w=window.open('','_blank');
    const go=link=>{ if(w&&!w.closed){w.location.href=link;} else {window.open(link,'_blank');} };
    let link=fallback; let apiOk=false;
    try{
      const c=new AbortController(); const t=setTimeout(()=>c.abort(),14000);
      const r=await fetch('/api/inspect?url='+encodeURIComponent(url)+(currentDomainId?'&domain_id='+encodeURIComponent(currentDomainId):''),{signal:c.signal}); clearTimeout(t);
      const d=await r.json(); if(d.inspection_link){ link=d.inspection_link; apiOk=true; }
    }catch(e){}
    console.log('[Inspect] API ok='+apiOk+' link='+link); go(link); try{navigator.clipboard?.writeText(url)}catch(e){}
    const m=$('msgInfo'); if(m){ m.innerHTML='<p>'+(apiOk?'Inspection directe':'URL copiée — collez dans GSC')+' : <b>'+esc(url)+'</b><br><small style=word-break:break-all>'+esc(link)+'</small></p>'; m.style.display='block'; setTimeout(()=>m.style.display='none',12000);} 
   try{ await HF('/api/track-inspect',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url})}); }catch(e){}
   await loadUrls();
   if(w){ const iv=setInterval(async()=>{ if(w.closed){ clearInterval(iv); await loadUrls(); }},700); setTimeout(()=>clearInterval(iv),120000); }
  }));
 el.querySelectorAll('[data-act="submit"]').forEach(b=>b.addEventListener('click',async function(){
  try{await HF('/api/track-submit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url:this.dataset.url})});}catch(e){}
  loadUrls();
 }));
 el.querySelectorAll('[data-act="reset"]').forEach(b=>b.addEventListener('click',async function(){
  try{await HF('/api/track-reset',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url:this.dataset.url})});}catch(e){}
  loadUrls();
 }));
}

$('filterNotIdx').addEventListener('change',applyFilter);
$('filterPriority').addEventListener('change',applyFilter);

$('domainSelect').addEventListener('change',function(){
 currentDomainId=Number(this.value)||null;
 if(currentDomainId) localStorage.setItem('indexauto.domain_id',String(currentDomainId));
 updateDomainLabel();
 loadUrls();
});

// Health check every 30s
setInterval(async()=>{
 try{const r=await HF('/api/urls'+domainQuery());const d=await r.json();if(!d.error&&!serverOk){serverOk=true;hideCB();loadUrls();}else if(!d.error&&serverOk){}}
 catch(e){if(serverOk){serverOk=false;CB('Connexion au serveur perdue. Vérifie que le serveur IndexAuto est en cours d\'exécution.','warn');}}
},30000);

$('runBtn').addEventListener('click',function(){
 this.disabled=true;this.textContent='Audit en cours…';
 const out=$('verifOutput'); out.style.display='block'; out.textContent='Démarrage...\n';
 HF('/run',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({domain_id:currentDomainId})}).then(r=>r.json()).then(d=>{
  if(d.error){out.textContent='Erreur: '+d.error;this.disabled=false;this.textContent="Lancer l'audit complet";return}
  out.textContent+='Audit lancé\n';
  const iv=setInterval(()=>{
   fetch('/status').then(r=>r.json()).then(s=>{
    if(s.output&&s.output.length){out.textContent=s.output.slice(-20).join('\n');out.scrollTop=out.scrollHeight}
    if(!s.running){clearInterval(iv);this.disabled=false;this.textContent="Lancer l'audit complet";
     if(s.complete&&!s.error)out.textContent+='\n✅ Terminé';else if(s.error)out.textContent+='\nErreur: '+s.error;
     loadUrls();
    }
   }).catch(()=>{});
  },1500);
  }).catch(e=>{out.textContent='Erreur: '+e.message;this.disabled=false;this.textContent="Lancer l'audit complet"});
});

$('resetStaleBtn').addEventListener('click', async function(){
 const btn=this; btn.disabled=true; btn.textContent='⏳ Reset en cours...';
 try{
  const r=await HF('/api/reset-stale',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({domain_id:currentDomainId})}); const d=await r.json();
  if(d.error)throw new Error(d.error);
  btn.textContent='✅ '+d.reset_count+' réinitialisées';
  setTimeout(()=>{btn.textContent='⏰ Reset soumissions >72h';btn.disabled=false;},3000);
  loadUrls();
 }catch(e){
  btn.textContent='❌ Erreur'; setTimeout(()=>{btn.textContent='⏰ Reset soumissions >72h';btn.disabled=false;},3000);
 }
});

// Add-domain modal
function openDomainModal(){
 $('saEmail').textContent=saEmail||'…';
 $('newDomain').value=''; $('newLabel').value=''; $('newSitemap').value=''; $('newDailyLimit').value='12';
 $('domainFormMsg').textContent=''; $('domainFormMsg').className='modal-msg';
 $('createDomainBtn').disabled=false; $('createDomainBtn').textContent='Ajouter le domaine';
 $('domainModal').style.display='flex';
 $('newDomain').focus();
}
function closeDomainModal(){ $('domainModal').style.display='none'; }
$('addDomainBtn').addEventListener('click',openDomainModal);
$('cancelDomainBtn').addEventListener('click',closeDomainModal);
$('domainModal').addEventListener('click',e=>{ if(e.target===$('domainModal')) closeDomainModal(); });
document.addEventListener('keydown',e=>{ if(e.key==='Escape') closeDomainModal(); });

$('createDomainBtn').addEventListener('click', async function(){
 const btn=this; const msg=$('domainFormMsg');
 const domain=$('newDomain').value.trim();
 if(!domain){ msg.textContent='Renseignez un domaine.'; msg.className='modal-msg err'; return; }
 btn.disabled=true; btn.textContent='Ajout en cours…'; msg.textContent='Vérification Search Console et sitemap…'; msg.className='modal-msg';
 try{
  const r=await HF('/api/domains',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
   domain,
   label:$('newLabel').value.trim(),
   sitemap_url:$('newSitemap').value.trim(),
   daily_limit:Number($('newDailyLimit').value)||12
  })});
  const d=await r.json();
  if(!r.ok||d.error) throw new Error(d.error||('HTTP '+r.status));
  msg.textContent='✅ '+(d.domain.label||d.domain.host)+' ajouté — '+d.imported+' URL(s) importée(s).';
  msg.className='modal-msg ok';
  currentDomainId=Number(d.domain.id);
  localStorage.setItem('indexauto.domain_id',String(currentDomainId));
  await loadDomains();
  await loadUrls();
  setTimeout(closeDomainModal,1200);
 }catch(e){
  msg.textContent='❌ '+e.message; msg.className='modal-msg err';
  btn.disabled=false; btn.textContent='Ajouter le domaine';
 }
});

window.addEventListener('focus',()=>{ if(Date.now()-lastLoad>1500) loadUrls(); });
document.addEventListener('visibilitychange',()=>{ if(!document.hidden && Date.now()-lastLoad>1500) loadUrls(); });
(async()=>{ await loadDomains(); await loadUrls(); })();
