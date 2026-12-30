const $=s=>document.querySelector(s);
const esc=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
let off=0,radarSig=null,radarKey="",manSig=null,manKey="",manPid=null,tf="1m",view="radar",mgSel=0,sensSel="normal",rcatSel=[],MK={},mCat="Tous",hMode="";
let sndOn=localStorage.snd!=="0",vibOn=localStorage.vib!=="0",lastAlert=null;
const nowS=()=>Date.now()/1000+off;
async function api(p,body){const o=body===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)};
 const r=await fetch(p,o);if(r.status===401){location.reload();throw 0}
 const j=await r.json().catch(()=>({}));if(!r.ok)throw new Error(j.detail||"Erreur");return j}
const hhmmss=t=>new Date(t*1000).toLocaleTimeString("fr-FR");
const mmss=d=>{d=Math.max(0,Math.ceil(d));return Math.floor(d/60)+":"+String(d%60).padStart(2,"0")};
const RESL={WIN:"GAGNÉ",LOSS:"PERDU",DRAW:"NUL",ANNULE:"ANNULÉ",PENDING:"EN ATTENTE",STOP:"STOP"};
const OUT={WIN_DIRECT:"Gagné direct",WIN_MG1:"Gagné MG1",WIN_MG2:"Gagné MG2",WIN_MG3:"Gagné MG3",LOST:"Perdu",STOPPED:"Stoppé",DRAW:"Nul",ANNULE:"Annulé",PENDING:"En cours"};
const SENSD={strict:"Strict (75 %+) : peu de signaux, plus sélectifs.",normal:"Normal (68 %+) : équilibre entre nombre et qualité.",large:"Large (62 %+) : plus de signaux, qualité plus basse. Ton taux réel te dira si c'est rentable."};
const ocls=o=>o.startsWith("WIN")?"WIN":o==="LOST"?"LOSS":o==="STOPPED"?"STOP":o;
const lv=r=>r.level?"MG"+r.level:"Direct";
const money=x=>(x>0?"+":"")+Number(x).toFixed(2);
const mcls=x=>x>0?"pos":x<0?"neg":"";
const resLabel=s=>s.result==="WIN"?(s.level?"GAGNÉ MG"+s.level:"GAGNÉ DIRECT"):(RESL[s.result]||s.result);

function beep(){try{const a=new(window.AudioContext||window.webkitAudioContext)(),o=a.createOscillator(),g=a.createGain();o.connect(g);g.connect(a.destination);o.frequency.value=880;g.gain.value=.15;o.start();o.stop(a.currentTime+.25)}catch(e){}}
function alertNew(s){if(lastAlert===s.id)return;lastAlert=s.id;if(sndOn)beep();if(vibOn&&navigator.vibrate)navigator.vibrate([150,70,150])}
function drawAl(){$("#snd").textContent=sndOn?"🔔":"🔕";$("#tsnd").textContent=sndOn?"🔔 Son : activé":"🔕 Son : coupé";$("#tvib").textContent=vibOn?"📳 Vibration : activée":"📴 Vibration : coupée"}
$("#snd").onclick=()=>{sndOn=!sndOn;localStorage.snd=sndOn?"1":"0";drawAl();if(sndOn)beep()};
$("#tsnd").onclick=$("#snd").onclick;
$("#tvib").onclick=()=>{vibOn=!vibOn;localStorage.vib=vibOn?"1":"0";drawAl();if(vibOn&&navigator.vibrate)navigator.vibrate(100)};

function strip(ch){
 if(!ch||!ch.length||(ch.length<2&&!(ch[0].mg_max>0)))return "";
 return `<div class="strip">${ch.map(r=>`${lv(r)} : ${RESL[r.result]||r.result}`).join(" › ")}</div>`}

const pr=v=>v==null?"—":String(v);
function detail(rows){
 return rows.map(r=>{const ov=["WIN","LOSS","DRAW"].includes(r.result)?` <button class="chip sm" data-ov="${r.id}:WIN">✓ Gagné</button> <button class="chip sm" data-ov="${r.id}:LOSS">✗ Perdu</button>`:"";
  return `<div class="strip">${lv(r)} · ${RESL[r.result]||r.result}${r.entry_price!=null?` · ${pr(r.entry_price)} → ${pr(r.close_price)} (${esc(r.src||"")})`:""}${ov}</div>`}).join("")}
document.addEventListener("click",async e=>{const t=e.target.dataset&&e.target.dataset.ov;if(!t)return;
 const [id,res]=t.split(":");if(!confirm("Corriger ce résultat en "+(res==="WIN"?"GAGNÉ":"PERDU")+" ? (marqué comme correction manuelle)"))return;
 try{await api("/api/override",{id:+id,result:res});loadHist();loadQS()}catch(x){alert(x.message)}});

function card(s,ch,busy){
 const rs=Array.isArray(s.reasons)?s.reasons:String(s.reasons||"").split(" | ").filter(Boolean);
 const why=`<ul class="why">${rs.map(x=>`<li>${esc(x)}</li>`).join("")}</ul>`;
 if(s.result==="STOP")return `<div class="glass sig STOPC"><div class="mk">${esc(s.name)}</div><div class="dir" style="font-size:26px">⛔ Stop, pas de martingale</div>${strip(ch)}${why}</div>`;
 const sd=(s.level===0&&s.mg_max>0&&s.solid)?s.solid.split(","):[];
 const sol=sd.length?`<div class="mut" style="margin-top:8px">Solidité (scénario test) : ${sd.map((v,i)=>`MG${i+1} ${v==="1"?"✓ solide":"✗ fragile"}`).join(" · ")}</div>`:"";
 const badge=s.level?`<div class="mgb">ENTRE MG${s.level}</div>`:"";
 let st;
 if(s.result==="PENDING")st=`<div class="cd" data-cd></div>`;
 else if(s.result==="LOSS"&&busy)st=`<div class="cd" style="font-size:20px">Réanalyse martingale…</div>`;
 else st=`<span class="res ${s.result}">${resLabel(s)}</span>`;
 const stake=s.stake>0?`<div class="cell"><span class="mut">Mise${s.level?" conseillée":""}</span><b>${Number(s.stake).toFixed(2)}</b></div><div class="cell"><span class="mut">Payout</span><b>${s.payout}%</b></div>`:"";
 const cp=s.result==="PENDING"?`<button class="chip sm copy" data-copy="${esc(s.name+" "+(s.direction==="BUY"?"ACHAT":"VENTE")+" "+hhmmss(s.entry_ts))}">📋 Copier</button>`:"";
 return `<div class="glass sig ${s.direction}"><div class="mut">${esc(s.category)}</div><div class="mk">${esc(s.name)}</div>${badge}
 <div class="dir">${s.direction==="BUY"?"▲ ACHAT":"▼ VENTE"}</div>${st}
 <div class="grid"><div class="cell"><span class="mut">Entrée</span><b>${hhmmss(s.entry_ts)}</b></div>
 <div class="cell"><span class="mut">Fiabilité</span><b>${s.reliability}%</b></div>${stake}</div>
 <div class="mut" style="margin-top:8px">Durée : ${s.tf>=60?s.tf/60+" min":s.tf+" s"}</div>${sol}${strip(ch)}${why}${cp}</div>`}
document.addEventListener("click",e=>{const t=e.target.dataset&&e.target.dataset.copy;if(!t)return;
 try{navigator.clipboard.writeText(t);e.target.textContent="✓ Copié"}catch(x){}});

function tick(){
 for(const [s,sel] of [[radarSig,"#rsig"],[manSig,"#msig"]]){
  if(!s||s.result!=="PENDING")continue;const e=document.querySelector(sel+" [data-cd]");if(!e)continue;
  const d=s.entry_ts-nowS();
  e.textContent=d>0?"Entrée dans "+mmss(d):(nowS()<s.entry_ts+s.tf?"En cours · fin "+mmss(s.entry_ts+s.tf-nowS()):"Vérification…")}}
setInterval(tick,250);

function drawDiag(g){
 if(!g||!g.time){$("#diag").textContent="Aucun scan effectué pour le moment.";return}
 const r=(a,b)=>`<div class="dg-row"><span>${a}</span><b>${b}</b></div>`;
 $("#diag").innerHTML=r("Heure du scan",hhmmss(g.time))+r("Marchés OTC actifs",g.total)+r("Marchés éligibles (payout + catégories)",g.eligible)+r("Marchés scannés",g.scanned)
 +r("Données insuffisantes",g.short)+r("Données périmées",g.stale)+r("Analysés",g.analyzed)+r("Sans direction claire",g.nodir)+r(`Candidats (≥ ${g.min_rel-10} %)`,g.cands)
 +(g.best.length?r("Meilleurs scores",g.best.map(b=>`${esc(b.name)} ${b.dir==="BUY"?"▲":"▼"} ${b.rel}%`).join("<br>")):"")
 +(g.error?r("Erreur",esc(g.error)):"")+(g.result?`<div style="margin-top:8px">${esc(g.result)}</div>`:"")}

async function pollRadar(){
 try{const d=await api("/api/radar");off=d.now-Date.now()/1000;
  $("#rt").checked=d.enabled;$("#rmsg").textContent=d.message;
  $("#rbar").style.width=d.total?Math.round(100*d.scanned/d.total)+"%":"0";
  drawDiag(d.diag);radarSig=d.signal;
  if(d.signal){const k=[d.signal.id,d.signal.result,d.chain.length,d.busy].join(":");
   if(k!==radarKey){$("#rsig").innerHTML=card(d.signal,d.chain,d.busy);radarKey=k;if(d.signal.result==="PENDING")alertNew(d.signal)}}
  else{$("#rsig").innerHTML="";radarKey=""}
 }catch(e){}}
async function pollStatus(){
 try{const s=await api("/api/status");off=s.now-Date.now()/1000;
  $("#st").className="pill"+(s.ok?" ok":"");
  $("#stt").textContent=s.ok?(s.demo?"Connecté · DÉMO":"Connecté · RÉEL"):"Déconnecté";
  const b=$("#ban");b.classList.toggle("hide",s.ok);b.textContent=s.ok?"":"⚠ "+(s.message||"Connexion perdue")+" — aucun signal tant que la connexion n'est pas rétablie."}
 catch(e){$("#st").className="pill";$("#stt").textContent="Serveur injoignable";$("#ban").classList.remove("hide");$("#ban").textContent="⚠ Serveur injoignable"}}
async function pollMan(){
 if(!manPid)return;
 try{const d=await api("/api/chain/"+manPid);const last=d.rows[d.rows.length-1];
  manSig=last;
  const k=[last.id,last.result,d.rows.length,d.busy].join(":");
  if(k!==manKey){$("#msig").innerHTML=card(last,d.rows,d.busy);manKey=k;if(last.level>0&&last.result==="PENDING")alertNew(last)}
 }catch(e){}}
async function loadQS(){
 try{const d=await api("/api/history");const s=d.stats;
  $("#qs").innerHTML=`<div class="cell"><span class="mut">Direct</span><b>${s.direct.rate===null?"—":s.direct.rate+"%"}</b></div>
  <div class="cell"><span class="mut">Avec MG</span><b>${s.mg.rate===null?"—":s.mg.rate+"%"}</b></div>
  <div class="cell"><span class="mut">Gain/perte</span><b class="${mcls(s.pnl.with_mg)}">${money(s.pnl.with_mg)}</b></div>`}catch(e){}}

$("#rt").onchange=e=>api("/api/radar/toggle",{enabled:e.target.checked});

const TFS=["5s","15s","30s","1m","2m","5m"];
$("#tfs").innerHTML=TFS.map(t=>`<button class="chip ${t===tf?"on":""}" data-t="${t}">${t}</button>`).join("");
$("#tfs").onclick=e=>{const t=e.target.dataset.t;if(!t)return;tf=t;document.querySelectorAll("#tfs .chip").forEach(c=>c.classList.toggle("on",c.dataset.t===t))};

function fillMk(){
 const q=$("#mq").value.trim().toUpperCase();let h="";
 for(const c of Object.keys(MK)){if(mCat!=="Tous"&&c!==mCat)continue;
  const it=MK[c].filter(x=>!q||x.name.toUpperCase().includes(q));if(!it.length)continue;
  h+=`<optgroup label="${esc(c)}">`+it.map(x=>`<option value="${esc(x.symbol)}">${esc(x.name)} · ${x.payout}%</option>`).join("")+`</optgroup>`}
 $("#mk").innerHTML=h||"<option value=''>Aucun marché</option>"}
function drawCats(){
 const cats=Object.keys(MK);
 $("#mcats").innerHTML=["Tous",...cats].map(c=>`<button class="chip sm ${c===mCat?"on":""}" data-c="${esc(c)}">${esc(c)}</button>`).join("");
 $("#rcats").innerHTML=`<button class="chip sm ${rcatSel.length?"":"on"}" data-c="">Tous</button>`+cats.map(c=>`<button class="chip sm ${rcatSel.includes(c)?"on":""}" data-c="${esc(c)}">${esc(c)}</button>`).join("")}
$("#mcats").onclick=e=>{const c=e.target.dataset.c;if(c===undefined)return;mCat=c;drawCats();fillMk()};
$("#rcats").onclick=async e=>{const c=e.target.dataset.c;if(c===undefined)return;
 if(c==="")rcatSel=[];else rcatSel=rcatSel.includes(c)?rcatSel.filter(x=>x!==c):[...rcatSel,c];
 drawCats();try{await api("/api/settings",{cats:rcatSel})}catch(x){}};
$("#mq").oninput=fillMk;
async function loadMarkets(){try{MK=await api("/api/markets");drawCats();fillMk()}catch(e){}}

$("#go").onclick=async()=>{
 $("#merr").textContent="";$("#go").disabled=true;$("#go").textContent="Analyse en cours…";
 try{const r=await api("/api/manual",{symbol:$("#mk").value,tf});off=r.now-Date.now()/1000;
  if(!r.direction){manPid=null;manSig=null;manKey="";$("#msig").innerHTML=`<div class="glass"><b>${esc(r.message)}</b><div class="mut">Fiabilité calculée : ${r.reliability}%</div></div>`}
  else{manPid=r.id;manSig=r;$("#msig").innerHTML=card(r,[r],false);manKey=[r.id,r.result,1,false].join(":")}
 }catch(e){$("#merr").textContent=e.message}
 $("#go").disabled=false;$("#go").textContent="Analyser la prochaine bougie"};

async function loadHist(){
 try{const d=await api("/api/history?mode="+hMode);const s=d.stats;
  $("#hf").innerHTML=[["","Tous"],["radar","Radar"],["manual","Manuel"]].map(([k,l])=>`<button class="chip sm ${k===hMode?"on":""}" data-h="${k}">${l}</button>`).join("");
  const rate=x=>x.rate===null?"—":x.rate+"%";const oc=s.outcomes||{};
  $("#stats").innerHTML=`<div class="grid"><div class="cell"><span class="mut">Victoire directe</span><b class="big">${rate(s.direct)}</b><span class="mut">${s.direct.wins} G · ${s.direct.losses} P · ${s.direct.draws} N</span></div>
  <div class="cell"><span class="mut">Avec martingale</span><b class="big">${rate(s.mg)}</b><span class="mut">${s.mg.wins} G · ${s.mg.lost} P · ${s.mg.stopped} stop</span></div></div>
  <div class="grid"><div class="cell"><span class="mut">Gain/perte avec MG</span><b class="${mcls(s.pnl.with_mg)}">${money(s.pnl.with_mg)}</b></div>
  <div class="cell"><span class="mut">Gain/perte direct seul</span><b class="${mcls(s.pnl.direct_only)}">${money(s.pnl.direct_only)}</b></div></div>
  <div class="grid"><div class="cell"><span class="mut">Radar (direct)</span><b>${rate(s.radar)}</b></div><div class="cell"><span class="mut">Manuel (direct)</span><b>${rate(s.manual)}</b></div></div>
  <div class="grid">${["WIN_DIRECT","WIN_MG1","WIN_MG2","WIN_MG3","LOST","STOPPED"].map(k=>`<div class="cell"><span class="mut">${OUT[k]}</span><b>${oc[k]||0}</b></div>`).join("")}</div>
  <div class="mut" style="margin-top:10px">Nuls exclus des taux · ${s.pending} en cours · gains calculés avec ta mise et le payout au moment du signal.</div>`;
  $("#list").innerHTML=d.items.length?d.items.map(i=>`<div class="h"><div><b>${esc(i.name)}</b><span class="tag">${i.mode==="radar"?"Radar":"Manuel"}</span><div class="mut">${i.direction==="BUY"?"▲ Achat":"▼ Vente"} · ${hhmmss(i.entry_ts)} · ${i.tf}s · ${i.reliability}%</div>${detail([i].concat(i.steps))}</div><div style="text-align:right"><span class="res ${ocls(i.outcome)}" style="margin:0">${OUT[i.outcome]||i.outcome}</span><div class="${mcls(i.pnl)}" style="margin-top:4px">${i.stake>0&&i.outcome!=="PENDING"?money(i.pnl):""}</div></div></div>`).join(""):'<div class="mut">Aucun signal pour le moment.</div>'
 }catch(e){}}
$("#hf").onclick=e=>{const h=e.target.dataset.h;if(h===undefined)return;hMode=h;loadHist()};
$("#out").onclick=async()=>{await api("/api/logout",{});location.reload()};
$("#clr").onclick=async()=>{if(!confirm("Effacer tout l'historique ? Cette action est définitive."))return;await api("/api/history/clear",{});loadHist();loadQS()};

function drawMg(){$("#mgc").innerHTML=[0,1,2,3].map(n=>`<button class="chip ${n===mgSel?"on":""}" data-m="${n}">${n?"MG"+n:"Désactivée"}</button>`).join("")}
function drawSens(){$("#sens").innerHTML=["strict","normal","large"].map(k=>`<button class="chip ${k===sensSel?"on":""}" data-s="${k}">${k[0].toUpperCase()+k.slice(1)}</button>`).join("");$("#sensd").textContent=SENSD[sensSel]}
$("#mgc").onclick=e=>{const m=e.target.dataset.m;if(m===undefined)return;mgSel=+m;drawMg()};
$("#sens").onclick=e=>{const s=e.target.dataset.s;if(!s)return;sensSel=s;drawSens()};
$("#sv").onclick=async()=>{try{const r=await api("/api/settings",{mg_level:mgSel,stake:parseFloat($("#stk").value),sens:sensSel,delay:parseInt($("#dly").value||"0")});
 mgSel=r.mg_level;sensSel=r.sens;$("#stk").value=r.stake;$("#dly").value=r.delay;drawMg();drawSens();$("#sm").textContent="Enregistré — s'applique aux prochains signaux."}catch(e){$("#sm").textContent=e.message}};
async function loadSet(){try{const r=await api("/api/settings");mgSel=r.mg_level;sensSel=r.sens;rcatSel=r.cats||[];$("#stk").value=r.stake;$("#dly").value=r.delay;drawMg();drawSens();drawCats()}catch(e){}}

document.querySelector("nav").onclick=e=>{const b=e.target.closest("button");const v=b&&b.dataset.v;if(!v)return;view=v;
 document.querySelectorAll("nav button").forEach(x=>x.classList.toggle("on",x.dataset.v===v));
 for(const n of["radar","manual","hist","set"])$("#v-"+n).classList.toggle("hide",n!==v);
 if(v==="hist")loadHist();if(v==="set")loadSet();if(v==="radar")loadQS()};
drawAl();drawMg();drawSens();loadSet();loadMarkets();loadQS();pollStatus();pollRadar();
setInterval(pollStatus,4000);setInterval(pollRadar,1000);setInterval(pollMan,2000);
setInterval(()=>{if(view==="hist")loadHist();if(view==="radar")loadQS()},15000);
