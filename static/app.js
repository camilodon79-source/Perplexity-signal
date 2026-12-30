const $=s=>document.querySelector(s);
const esc=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
let off=0,radarSig=null,manSig=null,lastRadarId=null,tf="1m",view="radar",statusOK=false;
const nowS=()=>Date.now()/1000+off;
async function api(p,body){const o=body===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)};
 const r=await fetch(p,o);if(r.status===401){location.reload();throw 0}
 const j=await r.json().catch(()=>({}));if(!r.ok)throw new Error(j.detail||"Erreur");return j}
const hhmmss=t=>new Date(t*1000).toLocaleTimeString("fr-FR");
const mmss=d=>{d=Math.max(0,Math.ceil(d));return Math.floor(d/60)+":"+String(d%60).padStart(2,"0")};
const RES={WIN:"GAGNÉ",LOSS:"PERDU",DRAW:"NUL",ANNULE:"ANNULÉ",PENDING:"EN ATTENTE"};

function card(s,id){
 const w=(s.reasons||"");const rs=Array.isArray(w)?w:String(w).split(" | ").filter(Boolean);
 return `<div class="glass sig ${s.direction}" id="${id}"><div class="mut">${esc(s.category)}</div><div class="mk">${esc(s.name)}</div>
 <div class="dir">${s.direction==="BUY"?"▲ ACHAT":"▼ VENTE"}</div>
 <div class="cd" data-cd></div>
 <div class="grid"><div class="cell"><span class="mut">Entrée</span><b>${hhmmss(s.entry_ts)}</b></div>
 <div class="cell"><span class="mut">Fiabilité</span><b>${s.reliability}%</b></div></div>
 <div class="mut" style="margin-top:8px">Durée : ${s.tf>=60?s.tf/60+" min":s.tf+" s"}</div>
 <div data-res></div><ul class="why">${rs.map(x=>`<li>${esc(x)}</li>`).join("")}</ul></div>`}

function tick(){
 for(const [s,sel] of [[radarSig,"#rsig"],[manSig,"#msig"]]){
  if(!s)continue;const e=document.querySelector(sel+" [data-cd]");if(!e)continue;
  const d=s.entry_ts-nowS();
  e.textContent=d>0?"Entrée dans "+mmss(d):(nowS()<s.entry_ts+s.tf?"En cours · fin "+mmss(s.entry_ts+s.tf-nowS()):"Vérification…");
  const r=document.querySelector(sel+" [data-res]");
  if(r)r.innerHTML=s.result&&s.result!=="PENDING"?`<span class="res ${s.result}">${RES[s.result]}</span>`:""}}
setInterval(tick,250);

async function pollRadar(){
 try{const d=await api("/api/radar");off=d.now-Date.now()/1000;
  $("#rt").checked=d.enabled;$("#rmsg").textContent=d.message;
  $("#rbar").style.width=d.total?Math.round(100*d.scanned/d.total)+"%":"0";
  radarSig=d.signal;
  if(d.signal){const h=$("#rsig");
   if(lastRadarId!==d.signal.id){h.innerHTML=card(d.signal,"rc");lastRadarId=d.signal.id;if(navigator.vibrate)navigator.vibrate([120,60,120])}}
  else{$("#rsig").innerHTML="";lastRadarId=null}
 }catch(e){}}
async function pollStatus(){
 try{const s=await api("/api/status");off=s.now-Date.now()/1000;statusOK=s.ok;
  $("#st").className="pill"+(s.ok?" ok":"");
  $("#stt").textContent=s.ok?(s.demo?"Connecté · DÉMO":"Connecté · RÉEL"):"Déconnecté";
  const b=$("#ban");b.classList.toggle("hide",s.ok);b.textContent=s.ok?"":"⚠ "+(s.message||"Connexion perdue")+" — aucun signal tant que la connexion n'est pas rétablie."}
 catch(e){$("#st").className="pill";$("#stt").textContent="Serveur injoignable";$("#ban").classList.remove("hide");$("#ban").textContent="⚠ Serveur injoignable"}}
async function pollMan(){
 if(!manSig||manSig.result!=="PENDING")return;
 try{const r=await api("/api/signal/"+manSig.id);manSig.result=r.result}catch(e){}}

$("#rt").onchange=e=>api("/api/radar/toggle",{enabled:e.target.checked});

const TFS=["5s","15s","30s","1m","2m","5m"];
$("#tfs").innerHTML=TFS.map(t=>`<button class="chip ${t===tf?"on":""}" data-t="${t}">${t}</button>`).join("");
$("#tfs").onclick=e=>{const t=e.target.dataset.t;if(!t)return;tf=t;document.querySelectorAll("#tfs .chip").forEach(c=>c.classList.toggle("on",c.dataset.t===t))};
async function loadMarkets(){
 try{const m=await api("/api/markets");
  $("#mk").innerHTML=Object.keys(m).map(c=>`<optgroup label="${esc(c)}">`+m[c].map(x=>`<option value="${esc(x.symbol)}">${esc(x.name)} · ${x.payout}%</option>`).join("")+`</optgroup>`).join("")||"<option>Aucun marché</option>"}catch(e){}}
$("#go").onclick=async()=>{
 $("#merr").textContent="";$("#go").disabled=true;$("#go").textContent="Analyse en cours…";
 try{const r=await api("/api/manual",{symbol:$("#mk").value,tf});off=r.now-Date.now()/1000;
  if(!r.direction){manSig=null;$("#msig").innerHTML=`<div class="glass"><b>${esc(r.message)}</b><div class="mut">Fiabilité calculée : ${r.reliability}%</div></div>`}
  else{manSig=r;$("#msig").innerHTML=card(r,"mc")}
 }catch(e){$("#merr").textContent=e.message}
 $("#go").disabled=false;$("#go").textContent="Analyser la prochaine bougie"};

async function loadHist(){
 try{const d=await api("/api/history");const s=d.stats;
  const rate=x=>x.rate===null?"—":x.rate+"%";
  $("#stats").innerHTML=`<div class="mut">Taux de réussite réel (nuls exclus)</div><div class="big">${rate(s.all)}</div>
  <div class="mut">${s.all.wins} gagnés · ${s.all.losses} perdus · ${s.all.draws} nuls · ${s.pending} en attente</div>
  <div class="grid"><div class="cell"><span class="mut">Radar</span><b>${rate(s.radar)}</b></div><div class="cell"><span class="mut">Manuel</span><b>${rate(s.manual)}</b></div></div>
  <div class="grid">${Object.entries(s.buckets).map(([k,v])=>`<div class="cell"><span class="mut">Fiab. ${k}</span><b>${rate(v)}</b><span class="mut">${v.wins+v.losses} trades</span></div>`).join("")}</div>`;
  $("#list").innerHTML=d.items.length?d.items.map(i=>`<div class="h"><div><b>${esc(i.name)}</b><span class="tag">${i.mode==="radar"?"Radar":"Manuel"}</span><div class="mut">${i.direction==="BUY"?"▲ Achat":"▼ Vente"} · ${hhmmss(i.entry_ts)} · ${i.tf}s · ${i.reliability}%</div></div><span class="res ${i.result}" style="margin:0">${RES[i.result]||i.result}</span></div>`).join(""):'<div class="mut">Aucun signal pour le moment.</div>'
 }catch(e){}}
$("#out").onclick=async()=>{await api("/api/logout",{});location.reload()};

document.querySelector("nav").onclick=e=>{const v=e.target.dataset.v;if(!v)return;view=v;
 document.querySelectorAll("nav button").forEach(b=>b.classList.toggle("on",b.dataset.v===v));
 for(const n of["radar","manual","hist"])$("#v-"+n).classList.toggle("hide",n!==v);
 if(v==="hist")loadHist()};
loadMarkets();pollStatus();pollRadar();
setInterval(pollStatus,4000);setInterval(pollRadar,1000);setInterval(pollMan,2500);
setInterval(()=>{if(view==="hist")loadHist()},10000);
