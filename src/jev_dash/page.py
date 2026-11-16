"""The dashboard page: one self-contained HTML file, no remote resources. All log text is inserted with textContent."""

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Jev dashboard</title>
<style>
:root{--bg:#f6f7f9;--fg:#1b1d21;--mut:#5d6470;--card:#fff;--bd:#d8dce2;--ok:#157a3a;--warn:#9a6200;--bad:#b3261e;--acc:#2455b3;--bar:#9db7ea}
@media (prefers-color-scheme:dark){:root{--bg:#14161a;--fg:#e8eaee;--mut:#9aa2ae;--card:#1d2026;--bd:#333943;--ok:#6fd58d;--warn:#f0b64a;--bad:#ff8a80;--acc:#8fb0f5;--bar:#3a5693}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif}
header{display:flex;flex-wrap:wrap;align-items:center;gap:.6rem 1.2rem;padding:.7rem 16px;border-bottom:1px solid var(--bd);background:var(--card)}
h1{font-size:1.1rem;margin:0}
nav{display:flex;flex-wrap:wrap;gap:.3rem}
nav button{border:1px solid var(--bd);background:transparent;color:var(--fg);padding:.3rem .7rem;border-radius:6px;cursor:pointer;font:inherit}
nav button[aria-current=true]{background:var(--acc);color:#fff;border-color:var(--acc)}
main{max-width:78rem;margin:0 auto;padding:1rem 16px 4rem}
.sub{color:var(--mut);font-size:.85rem}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(19rem,1fr));gap:.8rem}
.card{background:var(--card);border:1px solid var(--bd);border-radius:10px;padding:.8rem 1rem}
.card h3{margin:0 0 .3rem;font-size:1rem}
.kv{display:flex;justify-content:space-between;gap:1rem;font-size:.9rem;border-top:1px solid var(--bd);padding:.15rem 0}
.kv span:first-child{color:var(--mut)}
.chip{display:inline-block;padding:0 .5rem;border-radius:999px;border:1px solid var(--bd);font-size:.8rem}
.up,.allow,.supported,.light{color:var(--ok);border-color:var(--ok)}
.warn,.flag,.standard,.strip{color:var(--warn);border-color:var(--warn)}
.down,.block,.kill,.heavy,.err{color:var(--bad);border-color:var(--bad)}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--bd);border-radius:10px;overflow:hidden;font-size:.88rem}
th,td{padding:.35rem .6rem;text-align:left;border-bottom:1px solid var(--bd);vertical-align:top;overflow-wrap:anywhere}
th{color:var(--mut);font-weight:600;white-space:nowrap}
tr.row{cursor:pointer}tr.row:hover{background:color-mix(in srgb,var(--acc) 10%,transparent)}
tr.sel{outline:2px solid var(--acc);outline-offset:-2px}
.wrap{overflow-x:auto}
.stats{display:flex;flex-wrap:wrap;gap:.4rem;margin:.6rem 0}
.banner{border-left:4px solid var(--warn);background:var(--card);padding:.5rem .8rem;margin:.6rem 0;border-radius:4px}
.detail{background:var(--card);border:1px solid var(--bd);border-radius:10px;padding:.8rem 1rem;margin:.8rem 0}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:var(--bg);border:1px solid var(--bd);border-radius:6px;padding:.5rem;max-height:22rem;overflow:auto;font-size:.82rem}
.bar{display:inline-block;height:.6rem;background:var(--bar);border-radius:3px;vertical-align:middle}
.ans{display:grid;grid-template-columns:9rem 1fr;gap:.2rem .8rem;font-size:.88rem;margin:.3rem 0}
.q{color:var(--mut);font-size:.8rem}
h2{font-size:1rem;margin:1.2rem 0 .3rem}
</style></head><body>
<header><h1>Jev dashboard</h1><nav id="nav"></nav><span class="sub" id="stamp"></span></header>
<main id="main">Loading...</main>
<script>
const TABS=[["overview","Overview"],["judge","Jev requests"],["router","Router"],["context","Context"],["scanner","Scanner"],["monitor","Monitor"],["factcheck","FactCheck"],["sources","Sources"]];
let tab="overview", sel=null, cache={};
function h(tag,attrs,...kids){const e=document.createElement(tag);for(const [k,v] of Object.entries(attrs||{})){if(k==="class")e.className=v;else if(k.startsWith("on"))e[k]=v;else e.setAttribute(k,v)}
 for(const c of kids.flat()){if(c==null||c===false)continue;e.append(c.nodeType?c:document.createTextNode(String(c)))}return e}
const sec=ms=>ms==null?"-":(ms<1000?ms+" ms":(ms/1000).toFixed(1)+" s");
function when(ts){if(ts==null)return "-";if(typeof ts==="number"){ts=new Date(ts*1000).toISOString().replace("T"," ").slice(0,19)}
 const s=String(ts);const today=new Date().toLocaleDateString("sv-SE");return s.startsWith(today)?s.slice(11,19):s.slice(5,10)+" "+s.slice(11,19)}
const usd=v=>v==null?"-":"$"+Number(v).toFixed(5);
const chip=(t,c)=>h("span",{class:"chip "+(c||t)},t==null?"-":t);
const kv=(k,v)=>h("div",{class:"kv"},h("span",{},k),h("span",{},v));
async function api(p){const r=await fetch(p);if(!r.ok)throw new Error(r.status);return r.json()}

function bars(probs){return Object.entries(probs||{}).map(([k,v])=>h("div",{},h("span",{class:"q"},k+" "),h("span",{class:"bar",style:"width:"+Math.round(v*120)+"px"}),h("span",{class:"q"}," "+Math.round(v*100)+"%")))}
function answer(a){if(!a)return "-";
 if(a.type==="yes_no")return h("div",{},"yes "+Math.round(a.p_yes*100)+"%",h("br"),h("span",{class:"bar",style:"width:"+Math.round(a.p_yes*160)+"px"}));
 if(a.type==="rate")return h("div",{},a.level+" (score "+a.score+", confidence "+Math.round(a.confidence*100)+"%)",bars(a.probabilities));
 if(a.type==="pick")return h("div",{},a.choice+" (confidence "+Math.round(a.confidence*100)+"%)",bars(a.probabilities));
 return h("pre",{},JSON.stringify(a,null,1))}

function table(cols,rows,onpick){
 const t=h("table",{},h("thead",{},h("tr",{},cols.map(c=>h("th",{},c[0])))));const b=h("tbody");
 rows.forEach((r,i)=>{const tr=h("tr",{class:"row"+(sel===i?" sel":""),onclick:()=>{sel=sel===i?null:i;render()}},cols.map(c=>h("td",{},c[1](r))));b.append(tr)});
 t.append(b);return h("div",{class:"wrap"},t)}
const count=(rows,f)=>{const m={};rows.forEach(r=>{const k=f(r);m[k]=(m[k]||0)+1});return m};
const stats=m=>h("div",{class:"stats"},Object.entries(m).map(([k,v])=>h("span",{class:"chip"},k+": "+v)));
function raw(r){const c={...r};for(const k of Object.keys(c))if(k.startsWith("_"))delete c[k];return h("div",{class:"detail"},h("pre",{},JSON.stringify(c,null,2)))}

function overview(o){
 const root=h("div");
 if(!o.log_state)root.append(h("div",{class:"banner"},"Requests show only a hash of what was asked. To see the text, add JEV_LOG_STATE=on to ",h("code",{},o.var.replace(/[\\/]var$/,"")+"/.env")," and restart the servers. The text is stored locally only (already redacted, cut at 8000 characters) and the log must not be shared."));
 const j=o.judge;
 root.append(h("h2",{},"Judge (Jev)"),h("div",{class:"grid"},
  h("div",{class:"card"},h("h3",{},"Jev requests"),kv("judge",o.judge_kind+(o.has_key?" (key set)":" (NO KEY)")),kv("requests (last 1000)",j.calls),kv("today",j.today),kv("errors",j.errors),kv("answered from cache",j.cached),kv("joint requests (several tools in one call)",j.joint),kv("median latency",sec(j.median_ms)),kv("input tokens",j.tokens),kv("cost",usd(j.cost_usd))),
  h("div",{class:"card"},h("h3",{},"Who asked"),Object.entries(j.by_tool).map(([k,v])=>kv(k,v)),h("div",{class:"sub"},"A joint call counts once for every tool in it.")),
  h("div",{class:"card"},h("h3",{},"Models"),Object.entries(j.models).map(([k,v])=>kv(k,v)))));
 const ms=o.models||[];root.append(h("h2",{},"Models the sessions ran"),h("div",{class:"grid"},h("div",{class:"card"},h("h3",{},"Router's view of each model"),
  ms.length?ms.map(m=>kv(m.id,chip(m.tier||(m.source==="registry"?"unmanaged":"unknown"),m.tier||(m.source==="registry"?"standard":"err")))):h("div",{class:"sub"},"No models recorded yet."),
  ms.some(m=>m.source==="unknown")?h("div",{class:"banner"},"A model is new to the router, which leaves it alone and only suggests. Run ",h("code",{},"python -m jev_router models prompt")," to get a research task for Claude, or ",h("code",{},"models add <id> <tier>")," to decide yourself."):h("div",{class:"sub"},"Every model is classified. A new family name appears here as unknown."))));
 root.append(h("h2",{},"Tool servers"),h("div",{class:"grid"},Object.entries(o.servers).map(([k,s])=>{
  const hh=s.health||{};const keys=Object.keys(hh).filter(x=>x!=="ok"&&typeof hh[x]!=="object").slice(0,8);
  return h("div",{class:"card"},h("h3",{},k," ",chip(s.up?"running":"not running",s.up?"up":"down")),h("div",{class:"sub"},s.what+" - port "+s.port),keys.map(x=>kv(x,String(hh[x]))),
   s.up?null:h("div",{class:"sub"},"Normal when the tool's Claude Code mod has not started it in this session."))})));
 const names={judge:"Judge log",router:"Router decisions",context:"Context advice",scanner:"Scanner",monitor:"Monitor",factcheck:"FactCheck rounds",sources:"Sources rounds",sources_filter:"Sources filter",sources_hook:"Sources hook"};
 root.append(h("h2",{},"Logs"),h("div",{class:"grid"},Object.entries(o.logs).map(([k,l])=>h("div",{class:"card"},h("h3",{},names[k]||k),kv("file",l.file),kv("records",l.exists?l.lines:"no file yet"),kv("last",when(l.last))))));
 return root}

function judge(recs){
 const root=h("div");root.append(stats({"requests":recs.length,"joint":recs.filter(r=>r._joint).length,"errors":recs.filter(r=>r.error).length,"cached":recs.filter(r=>r.cached).length}));
 root.append(table([["Time",r=>when(r.ts)],["Tool(s)",r=>r._tools.join(" + ")+(r._joint?" (joint)":"")],["Questions",r=>Object.keys(r.questions||{}).length],["Asked",r=>r.state!=null?(r.state.slice(0,70)+(r.state.length>70?"...":"")):r.state_chars+" chars (hash only)"],["Result",r=>r.error?chip("error","err"):chip(r.cached?"cache":"ok",r.cached?"warn":"up")],["Latency",r=>sec(r.latency_ms)],["Tokens",r=>r.input_tokens],["Cost",r=>usd(r.cost_usd)]],recs));
 const r=recs[sel];if(r){const d=h("div",{class:"detail"});
  d.append(h("h3",{},"Request "+when(r.ts)+" by "+r._tools.join(" + ")),kv("model",r.model),kv("request id",r.request_id||"-"),kv("input chars",r.state_chars),kv("sha256",String(r.state_sha256||"").slice(0,16)+"..."));
  d.append(h("h2",{},"What was asked"));
  if(r.state!=null){d.append(h("pre",{},r.state));if(r.state_truncated)d.append(h("div",{class:"sub"},"Cut at 8000 characters; the request was "+r.state_chars+" characters."))}
  else d.append(h("div",{class:"sub"},"The text was not stored (hash only). Set JEV_LOG_STATE=on to keep it."));
  d.append(h("h2",{},r.error?"Error":"What Jev answered"));
  if(r.error)d.append(h("pre",{},r.error));
  else{const g=h("div",{class:"ans"});for(const [k,q] of Object.entries(r.questions||{})){g.append(h("div",{},k,h("div",{class:"q"},q.instructions||"")),h("div",{},answer((r.answers||{})[k])))}d.append(g)}
  root.append(d)}
 return root}

function router(recs){const root=h("div");
 root.append(stats(count(recs,r=>r.tier||"none")),stats(count(recs,r=>"mode "+(r.mode||"?"))));
 root.append(table([["Time",r=>when(r.ts)],["Tier",r=>chip(r.tier||"-")],["Model",r=>(r.model||"-")+" / "+(r.effort||"-")],["Reason",r=>r.reason||r.error||"-"],["Running",r=>r.current_model||"-"],["Context",r=>r.context_tokens==null?"-":r.context_tokens.toLocaleString()],["Judge",r=>sec(r.judge_ms)],["Cached",r=>r.cached?"yes":"no"]],recs));
 const r=recs[sel];if(r){const d=h("div",{class:"detail"},h("h3",{},"Signals the judge gave"));const s=r.signals||{};for(const [k,v] of Object.entries(s))d.append(kv(k,v));root.append(d,raw(r))}
 return root}
function context(recs){const root=h("div");root.append(stats(count(recs,r=>(r.decision||{}).action||"?")));
 root.append(table([["Time",r=>when(r.ts)],["Advice",r=>chip((r.decision||{}).action||"-",(r.decision||{}).action==="keep"?"up":"warn")],["Why",r=>(r.decision||{}).reason||"-"],["Context",r=>(r.context_tokens||0).toLocaleString()],["P(continue)",r=>r.p_continue],["Judge used",r=>r.judge_used?"yes":"no"],["Shared call with",r=>(r.joint_tools||[]).join(", ")||"-"]],recs));
 if(recs[sel])root.append(raw(recs[sel]));return root}
function scanner(recs){const root=h("div");root.append(stats(count(recs,r=>r.action||"?")),stats(count(recs,r=>r.source||"?")));
 root.append(table([["Time",r=>when(r.ts)],["Source",r=>r.source],["Trust",r=>r.trust],["Action",r=>chip(r.action)],["Risk",r=>r.risk],["Rules",r=>(r.rules||[]).join(", ")||"-"],["Chars",r=>r.chars],["Layer 3",r=>(r.layer3||{}).status||"-"]],recs));
 if(recs[sel])root.append(raw(recs[sel]));return root}
function monitor(recs){const root=h("div");root.append(stats(count(recs,r=>r.action||r.event||"?")));
 root.append(table([["Time",r=>when(r.ts)],["Tool",r=>r.tool||r.event],["Action",r=>chip(r.action||"-")],["Would",r=>r.would||"-"],["Mode",r=>r.mode||"-"],["Rules",r=>(r.rules||[]).join(", ")||"-"],["What",r=>r.summary||"-"],["ms",r=>r.latency_ms==null?"-":r.latency_ms]],recs));
 if(recs[sel])root.append(raw(recs[sel]));return root}
function factcheck(recs){const root=h("div");
 root.append(table([["Time",r=>when(r.time)],["Round",r=>r.round],["Summary",r=>r.summary]],recs));if(recs[sel])root.append(raw(recs[sel]));return root}
function generic(recs){const root=h("div");if(!recs.length){root.append(h("div",{class:"sub"},"No records yet."));return root}
 const keys=Object.keys(recs[0]).filter(k=>typeof recs[0][k]!=="object").slice(0,7);
 root.append(table(keys.map(k=>[k,r=>(k==="ts"||k==="time")?when(r[k]):String(r[k]??"-")]),recs));if(recs[sel])root.append(raw(recs[sel]));return root}

const VIEWS={judge,router,context,scanner,monitor,factcheck,sources:generic};
const NOTES={judge:"Every call to the judge, newest first. Click a row to see what was asked and what Jev answered.",router:"Which model and effort the router chose for each prompt, and the signals behind it.",context:"Compact / clear advice from the context tool. It never runs /compact or /clear itself.",scanner:"Text the scanner checked before the model read it.",monitor:"What the monitor decided about the agent's tool calls.",factcheck:"Correction rounds of the fact checker.",sources:"Source-policy filtering (empty until the Sources tool has run)."};
let busy=false;
async function render(){if(busy)return;busy=true;try{
 document.querySelectorAll("#nav button").forEach(b=>b.setAttribute("aria-current",String(b.dataset.t===tab)));
 const main=h("div");
 if(tab==="overview"){if(!cache.overview)cache.overview=await api("/api/overview");main.append(overview(cache.overview))}
 else{main.append(h("div",{class:"sub"},NOTES[tab]||""));if(!cache[tab])cache[tab]=(await api("/api/log/"+tab+"?limit=200")).records;main.append(VIEWS[tab](cache[tab]))}
 const m=document.getElementById("main");const y=window.scrollY;m.replaceChildren(main);window.scrollTo(0,y);
 document.getElementById("stamp").textContent="updated "+new Date().toLocaleTimeString("sv-SE")+" (refreshes every 5 s while no row is open)";
}catch(e){document.getElementById("main").textContent="Could not read the dashboard data: "+e.message}finally{busy=false}}
async function refresh(){cache={};await render()}
const nav=document.getElementById("nav");TABS.forEach(([k,l])=>nav.append(h("button",{"data-t":k,onclick:()=>{tab=k;sel=null;refresh()}},l)));
refresh();setInterval(()=>{if(!document.hidden&&sel===null)refresh()},5000);
</script></body></html>
"""
