---
schema: rt/1
thread: 2026-12-23-helpers-and-live-view-design
stage: "01"
role: proposal
participant: codex-a
responds_to: []
requests_response_from: []
expected_response_paths: []
independence: procedurally-independent
captured_at: 2026-12-23T12:19:18-08:00
authoritative_sources:
  - "Operator launch brief, checked Bridge facts and SCENARIO supplied at stage 01 dispatch"
  - "round-table/2026-12-23-helpers-and-live-view-design/00-thread.md, stage 01 dispatch"
status: submitted
---

## Decision delta

- **Verdict:** Build one live deck with two renderers. Ship the overhead plan first. Make the dimensional bridge an optional presentation of the same seats, links and controls.
- **Positions changed:** Initial proposal. I would constrain the camera and keep messages available after their animations finish.
- **Blockers:** Accurate live round-table progress needs a better signal than a shell launch. The other views can proceed independently.
- **Next action:** Compare the two appendix scenes at both target sizes. After ten seconds away, try finding the pending decision, its folder and the last report without waiting for another animation.

## Body

I did not inspect any pending/ directory other than my own.

I authored both mockups and the design below. Neither has received independent review. The timestamp identifies the supplied dispatch snapshot. I made no runtime probes.

### The watch floor

A high observation gallery looks down two broad, stepped banks of consoles. Beyond their forward edge, a blue atmospheric limb disappears behind massive window ribs. Deep seams, maintenance markings and tiny edge lights give the room scale. Six small ceramic attendants wear luminous headsets at real, individually labelled stations. The ship has a job. Its floor plan answers **where**, its occupants answer **who**, and the illuminated paths answer **with whom**.

The sidebar already handles finding a named chat. The additional value here is seeing several simultaneous relationships and the reason a busy-looking caller has stopped producing output. In the supplied opening frame, four working, one done and one needing you appear above three named floor sections. The orange exclamation leads directly to DeepSeek in tile-app and the proposed push. Two Opus seats have different titles, neighbours and activities. You can distinguish them without reading a transcript.

### Reading the deck

- **Folder** — a continuous recessed platform with a nameplate and occupied-seat count. Keep its location stable as work changes.
- **Chat** — a full station. Its plaque carries harness, role, model, task and current action. Select to inspect the session, then open its actual chat. Keyboard navigation follows reading order.
- **Helper** — another full station, with a labelled connection to its caller. Put relatives together when possible. Across folders, use paired edge markers with the counterpart's name. Reveal the full route on focus.
- **Native subagent** — a little instrument attached to its owner's desk, with an active count. Expand to see call names and durations. It gets no independent chair unless Bridge owns a separate session.
- **Round table** — a shared circular instrument between attendees, with the round number when known. A verified reviewer gets a seat. An observed script alone gets a small `Review launched` instrument with unknown completion.
- **You** — a fixed destination at the right rail. Selecting its count cycles outstanding requests, oldest first. Open the original request to act. The deck cannot approve anything.

Starting has a dashed outline and `Starting`. Working has a silver rotating gap and `Working`. Waiting has an amber diamond, `Needs you` and the question. Unseen completion has a green check and `Done`. Seen idle has an outline circle and `Ready`. Failure has a red cross and `Failed`. Stopped has a grey square and `Stopped`. Harness tint stays on equipment. State symbols and words survive monochrome. Looking at the overview never marks a chat seen.

A handover sends one light along a named connection. A report travels back. A retained arrow shows the last direction. The bottom strip prints sender, recipient and actual message. In production, expand it into a chronological exchange history with links to source turns. Include recorded cost only when known. Leave private message previews collapsible. Never turn stream fragments into traffic.

### Scale and rendering

One agent occupies a generously framed desk with its current action enlarged. Four sessions mean four seats, including two in one repo. At twelve, use three banks of four compact plaques and shrink scenery first. At minimum size, retain model, title and state, moving activity into the selected strip. Eight folders become numbered contiguous groups with repeated headings across bank breaks. If space runs out, scroll complete banks and keep the outstanding-request rail pinned. Exclude dormant saved sessions by default. Keep recently finished seats until dismissed or the watch is reset.

The 2D/3D switch preserves selection, floor coordinates, history and focus. Use shared HTML controls over SVG or an orthographic three.js scene. Plan is the default. Light 3D uses instancing, pixel ratio one, painted lighting and no shadows. Enhanced adds one modest shadow map and finer geometry only after measuring headroom. Use a stationary camera. Redraw geometry on changes, animate small overlays at 20 Hz and stop everything offscreen. On graphics loss retain the controls, switch to the plan and offer to restore 3D after rebuilding resources.

Leave out walking, camera tours, simulated typing, continuous particle traffic and idle crew chatter. For reliable reconstruction request stable exchange IDs, ordered timestamps, an explicit review participant/start/finish record including background runs, and a link from each review to its source session. Persist seating preferences locally. No model-generated summaries.

## Objections

| ID | Class | Objection |
|---|---|---|
| codex-a/O1 | preference | A freely navigable world would make the operator search for an occluded decision after the novelty fades. Keep an overview camera and allow temporary focus only. |
| codex-a/O2 | factual | A shell launch alone cannot establish that a particular reviewer is still working, has returned a report or has completed a round. |

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| The opening counts, identities and relationship pairs follow the supplied moment. | accepted | Launch SCENARIO.agents, including `of` and `state`. |
| Session seats and subordinate instruments preserve the requested headcount. | inference | Operator's four-session example and supplied distinction between sessions and subagent call IDs. |
| A fixed layout and retained exchanges should improve reorientation, including O1. | inference | The operator's two-second question requires simultaneous visibility. A transient packet can pass while attention is elsewhere. |
| O2 limits live review claims. | inference | Supplied round-table observations include background shell commands. Launch and completion are distinct events. |
| Light rendering and a recovery path are justified. | accepted | Supplied Iris Xe measurements, hidden-view constraint and Remote Desktop context-loss observation. |
| Actual legibility, frame time and recovery of these mockups. | not checked | Static review only under the launch envelope. The examples demonstrate the supplied six-seat moment, each in one mode. They do not implement the production switch, history browser or chat navigation. |

## Evidence appendix

### A. Overhead plan

```html
<!-- mockup: watch-floor-2d.html -->
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Bridge · Watch floor · Plan</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#05090e;color:#ecf2f8;font:14px 'Segoe UI',sans-serif;height:100vh;display:grid;grid-template-rows:clamp(48px,7.8vh,68px) 1fr clamp(76px,12vh,106px);overflow:hidden}
header,footer,.summary,.brand,.stat,.line,.stationTop,.route,.you{display:flex;align-items:center}
header{padding:0 3%;justify-content:space-between;background:#0c1118;border-bottom:1px solid #34404f;z-index:2}
.brand{gap:13px;font-weight:600;font-size:clamp(18px,1.55vw,24px);letter-spacing:-.5px}.mark{width:30px;height:30px;color:#b6e7f7}
.mono,.mode,.stat,.zone,.route,.you,.stationTop,.time,.source{font:600 12px 'Cascadia Mono',Consolas,monospace;letter-spacing:.06em;text-transform:uppercase}
.mode{color:#92a9bc;border-left:1px solid #3a4550;padding-left:15px;margin-left:3px}.summary{gap:clamp(16px,3vw,48px)}.stat{gap:8px;color:#b7c5d3;letter-spacing:0;text-transform:none;font:15px 'Segoe UI',sans-serif}.stat b{color:#f5f8fc;font-size:18px}.time{color:#b9c8d6;letter-spacing:.1em;font-size:15px}
main{position:relative;overflow:hidden;min-height:0;isolation:isolate;background:#050a10}.floor{position:absolute;inset:0;width:100%;height:100%;z-index:-1}
.zone{position:absolute;display:flex;gap:10px;align-items:center;color:#d2e1ec;letter-spacing:.09em;font-size:clamp(12px,1vw,15px);transform:translateY(-50%)}.zone i{display:block;width:17px;height:12px;background:#8ba5ba;clip-path:polygon(0 0,40% 0,51% 22%,100% 22%,100% 100%,0 100%)}.zone span{color:#8196aa;font-size:12px}
.crew{position:absolute;transform:translateX(-50%);height:17.5%;width:25%;overflow:visible}.station{position:absolute;width:26%;height:18.4%;transform:translateX(-50%);border:1px solid #40505f;border-top:2px solid #678094;background:linear-gradient(110deg,#18232f,#101820 85%);border-radius:5px;padding:0 clamp(9px,1.02vw,16px);display:flex;flex-direction:column;justify-content:center;gap:clamp(1px,.34vh,4px);box-shadow:0 6px 13px #0006;cursor:pointer;color:inherit;text-align:left;font:inherit}
.station:hover,.station:focus-visible,.station.selected{outline:2px solid #b3d9ee;outline-offset:2px}.stationTop{justify-content:space-between;width:100%;letter-spacing:.035em;color:var(--h)}.state{display:flex;align-items:center;gap:6px;color:var(--s);text-transform:none;letter-spacing:0;font:600 clamp(12px,1vw,14px) 'Segoe UI',sans-serif}.sig{display:inline-grid;place-items:center;width:14px;height:14px;line-height:1;font-size:14px;font-style:normal;font-weight:700;flex:none;color:var(--s)}.working .sig,.spin{border:2px solid currentColor;border-right-color:transparent;border-radius:50%;transform:rotate(var(--spin,0deg))}.spin{width:14px;height:14px;display:inline-block;color:#cfd7e2}.needs_you{border-color:#ff942f;background:linear-gradient(110deg,#362516,#1b1919);box-shadow:0 0 22px #ff8a1f18}.done{border-top-color:#4ade80}.needs_you .sig,.alert{background:#ff951f;color:#17100a;clip-path:polygon(50% 0,100% 50%,50% 100%,0 50%);width:17px;height:17px;text-align:center;font:bold 13px/17px 'Segoe UI'}
.model{font-size:clamp(17px,1.55vw,23px);font-weight:650;letter-spacing:-.45px;line-height:1.12}.task,.doing{font-size:clamp(12px,1.04vw,15px);line-height:1.24;color:#c3cfdb}.doing{color:#9bafc0}.needs_you .doing{color:#ffc181}.model,.task,.doing{width:100%;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.route{position:absolute;width:17%;height:36px;transform:translate(-50%,-50%);justify-content:center;color:#a7d9eb;font-size:12px;letter-spacing:.05em}.wire{position:absolute;left:0;right:0;top:75%;height:2px;background:#668fa4;box-shadow:0 0 8px #66cfff33}.wire:before,.wire:after{content:'';position:absolute;top:-3px;width:8px;height:8px;border:1px solid #a5d6e8;transform:rotate(45deg);background:#182631}.wire:after{right:0}.route strong{position:absolute;top:0;font-weight:500;white-space:nowrap}.arrow{position:absolute;top:75%;left:50%;transform:translate(-50%,-50%);font:18px/16px 'Segoe UI';padding:0 4px;background:#14212c}.pulse{position:absolute;width:13px;height:6px;border-radius:4px;top:75%;background:#e2faff;box-shadow:0 0 11px 4px #64d9ff;transform:translate(-50%,-50%);display:none}
.you{position:absolute;transform:translate(-50%,-50%);flex-direction:column;gap:2px;color:#ffc17a}.you svg{width:31px;height:31px}.request{width:5%;color:#ffab52}.request .wire{background:#bd7532;top:50%}.request .wire:before,.request .wire:after{border-color:#ffad52}.request .arrow,.request .pulse{top:50%}.request .pulse{background:#fff0cf;box-shadow:0 0 12px 4px #ff9228}
footer{border-top:1px solid #344455;background:#0d141d;padding:0 3%;gap:2.1vw;min-width:0}.rail{width:15%;flex:none;border-right:1px solid #344455;display:grid;gap:6px}.rail b{font-size:clamp(15px,1.35vw,19px)}.rail span{color:#8fa5b7}.source{color:#a6dbee;letter-spacing:.04em;margin-bottom:5px}.message{font-size:clamp(14px,1.2vw,18px);color:#edf3f8;line-height:1.25}.content{min-width:0;flex:1}.right{font-size:12px;color:#9aafbf;text-align:right;white-space:nowrap}.right b{display:block;color:#dbe6ef;font-weight:500;margin-bottom:4px}
@media(max-width:1050px){.mode{display:none}.summary{gap:18px}.stat{font-size:14px}.stationTop{letter-spacing:0}.station{width:28%;padding:0 8px}.right{display:none}.zone{gap:6px}.route{width:16%}.request{width:5%}.source{margin-bottom:3px}.rail{width:16%}}
</style>
<script src="./scenario.js"></script>
</head>
<body>
<header><div class="brand"><svg class="mark" viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 23V10l13-6 13 6v13M3 16l13-6 13 6M8 25l8-5 8 5M16 11v9"/></svg>Live deck<span class="mode">02D / Plan</span></div><div class="summary"><span class="stat"><i class="spin"></i><b id="working"></b> working</span><span class="stat"><span style="color:#4ade80">✓</span><b id="done"></b> done</span><span class="stat" style="color:#ffaf60"><i class="alert">!</i><b id="needs"></b> needs you</span></div><div class="time" id="clock"></div></header>
<main id="deck">
<svg class="floor" viewBox="0 0 1200 600" preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg">
<defs>
<linearGradient id="sea" x2="0" y2="1"><stop stop-color="#5796ab"/><stop offset=".12" stop-color="#254e69"/><stop offset="1" stop-color="#08111e"/></linearGradient>
<linearGradient id="plate" x2="0" y2="1"><stop stop-color="#1a2936"/><stop offset="1" stop-color="#0d151f"/></linearGradient>
<linearGradient id="edge" x2="0" y2="1"><stop stop-color="#5a7180"/><stop offset=".24" stop-color="#283946"/><stop offset="1" stop-color="#101720"/></linearGradient>
<pattern id="grid" width="30" height="30" patternUnits="userSpaceOnUse"><path d="M30 0H0V30" fill="none" stroke="#9bbbd0" opacity=".065"/></pattern>
<pattern id="vent" width="9" height="7" patternUnits="userSpaceOnUse"><path d="M2 0v7" stroke="#425660" stroke-width="3"/></pattern>
<pattern id="stars" width="229" height="74" patternUnits="userSpaceOnUse"><g fill="#b7d5e9"><circle cx="21" cy="8" r=".9"/><circle cx="109" cy="18" r="1.2"/><circle cx="186" cy="45" r=".6"/><circle cx="63" cy="35" r=".6"/><circle cx="206" cy="7" r=".6"/></g></pattern>
<g id="bank"><path d="M20 0H1180L1195 15V215L1180 235H20L5 215V15Z" fill="url(#plate)" stroke="#425666"/><path d="M20 0H1180L1195 15V215L1180 235H20L5 215V15Z" fill="url(#grid)"/><path d="M13 26V208L29 226H1171L1187 208V26M407 30V215M791 30V215" stroke="#2c414f" fill="none"/><path d="M21 48V180M1179 48V180" stroke="#7497a8" stroke-width="2"/><path d="M24 236H1176L1166 246H34Z" fill="url(#edge)"/><path d="M70 241H177M1023 241H1130M545 241H655" stroke="#85bbd0" stroke-width="2"/><path d="M288 16H1146" stroke="#314654"/><rect x="1086" y="11" width="69" height="9" fill="url(#vent)"/></g>
</defs>
<rect width="1200" height="100" fill="#050b15"/><rect width="1200" height="100" fill="url(#stars)"/>
<ellipse cx="600" cy="265" rx="704" ry="241" fill="url(#sea)" stroke="#96e2f8" stroke-width="2"/><ellipse cx="600" cy="267" rx="704" ry="239" fill="none" stroke="#71c5ed" opacity=".3" stroke-width="6"/>
<path d="M0 0H70L126 68H0M1200 0H1130L1074 68H1200M244 0H266L291 70H257M934 0H956L943 70H909" fill="#172331" stroke="#40505e" stroke-width="2"/>
<path d="M0 57L150 67H1050L1200 57V80H0Z" fill="url(#edge)"/><path d="M214 69H986" stroke="#b4e4ef" stroke-width="2" opacity=".7"/>
<use href="#bank" y="75"/><use href="#bank" y="327"/>
<path d="M792 327V562" stroke="#05090e" stroke-width="12"/><path d="M783 334V555M801 334V555" stroke="#526c7c" fill="none"/>
<path d="M781 355V413M803 355V413" stroke="#82bfd4" stroke-width="2"/><rect x="30" y="586" width="1140" height="6" fill="url(#vent)"/>
</svg>
<div class="zone" style="left:4%;top:15.7%"><i></i>harbor <span>03</span></div>
<div class="zone" style="left:4%;top:57.7%"><i></i>film-lab <span>02</span></div>
<div class="zone" style="left:68.5%;top:57.7%"><i></i>tile-app <span>01</span></div>
<div class="you" style="left:94%;top:66.8%"><svg viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="1.7"><circle cx="16" cy="16" r="15"/><circle cx="16" cy="12" r="4"/><path d="M7 24Q16 13 25 24"/></svg>You</div>
</main>
<footer><div class="rail"><b id="rail">Exchange</b><span class="mono" id="type">On watch</span></div><div class="content"><div class="source" id="source"></div><div class="message" id="message"></div></div><div class="right"><b>Station details</b>Select a seat</div></footer>
<script>
const S=window.SCENARIO,$=id=>document.getElementById(id),deck=$('deck');
const tint={claude:'#e9a379',codex:'#7fd1ae',vibe:'#f08cb8',opencode:'#a2baff'};
const status={working:['Working','#cfd7e2',''],done:['Done','#4ade80','✓'],needs_you:['Needs you','#ffac56','!'],idle:['Ready','#aebbc8','○']};
const roles={chat:'Chat',reviewer:'Review',helper:'Helper'};
const seats={},routes=[];let selected=null,agents,last,index,previous=-1;
$('clock').textContent=S.clock;
function crew(c){return `<svg class="crew" viewBox="0 0 240 106" aria-hidden="true">
<ellipse cx="120" cy="57" rx="99" ry="46" fill="#08111b" stroke="#425869" stroke-width="2"/>
<ellipse cx="120" cy="57" rx="91" ry="40" fill="none" stroke="#7592a3" stroke-dasharray="3 8"/>
<path d="M19 72L9 52 29 27 74 8H166L211 27 231 52 221 72 179 66 156 40H84L61 66Z" fill="#253745" stroke="#698192" stroke-width="2"/>
<path d="M17 53L35 32 75 15H165L205 32 223 53 210 60 176 48 153 33H87L64 48 30 60Z" fill="#071622" stroke="#0c1118" stroke-width="3"/>
<g fill="${c}"><path d="M30 48L40 36 74 22 77 28 48 41 38 51Z M210 48L200 36 166 22 163 28 192 41 202 51Z"/><rect x="85" y="20" width="70" height="4" rx="2"/><path d="M88 28h26v2H88zM122 28h17v2h-17zM145 28h7v2h-7z"/></g>
<g stroke="#788da1" stroke-width="2" fill="#172736"><path d="M53 52l28-10 5 15-27 11Z M187 52l-28-10-5 15 27 11Z"/><rect x="84" y="48" width="72" height="50" rx="19"/></g>
<path d="M94 78L72 58M146 78L168 58" stroke="#d7e1e7" stroke-linecap="round" stroke-width="13"/>
<path d="M89 78Q120 66 151 78L146 96Q120 104 94 96Z" fill="#47596a" stroke="#96a9b7"/>
<rect x="96" y="37" width="48" height="46" rx="18" fill="#b7c8d5" stroke="#06121c" stroke-width="3"/>
<path d="M101 56Q120 44 139 56V48Q120 35 101 48Z" fill="#142432"/><path d="M105 64Q120 73 135 64" stroke="#edf5f8" stroke-width="4" fill="none"/>
<g fill="${c}"><rect x="91" y="50" width="8" height="20" rx="3"/><rect x="141" y="50" width="8" height="20" rx="3"/><path d="M103 90h34v3h-34z"/></g></svg>`}
S.agents.forEach((a,i)=>{
 const x=18+32*(i%3),y=i<3?0:42,c=tint[a.harness];
 deck.insertAdjacentHTML('beforeend',crew(c));const g=deck.lastElementChild;
 g.style.left=x+'%';g.style.top=(15.2+y)+'%';
 const b=document.createElement('button');b.className='station';b.style.left=x+'%';b.style.top=(32.6+y)+'%';b.style.setProperty('--h',c);
 b.innerHTML='<span class="stationTop"><span></span><span class="state"><i class="sig"></i><span></span></span></span><span class="model"></span><span class="task"></span><span class="doing"></span>';
 b.firstElementChild.firstElementChild.textContent=a.harness+' · '+roles[a.kind];b.querySelector('.model').textContent=a.model;b.querySelector('.task').textContent=a.title;
 b.onclick=()=>{selected=selected===a.id?null:a.id;paint()};deck.append(b);seats[a.id]=b;
});
function route(a,b,x,y,label){const d=document.createElement('div');d.className='route'+(b==='you'?' request':'');d.style.left=x+'%';d.style.top=y+'%';d.innerHTML='<div class="wire"></div><strong></strong><span class="arrow"></span><i class="pulse"></i>';d.querySelector('strong').textContent=label;deck.append(d);routes.push({a,b,d,ev:null})}
route('c1','r1',34,24.5,'Review · 2/3');route('c3','h1',34,66.5,'Helper');route('c4','you',89.5,66.8,'');
function reset(){agents=Object.fromEntries(S.agents.map(a=>[a.id,{...a}]));last=null;index=0;routes.forEach(r=>r.ev=null)}
function name(id){return id==='you'?S.you.name:agents[id].model}
function paint(){
 const all=Object.values(agents);
 for(const a of all){const b=seats[a.id],[word,color,icon]=status[a.state];b.className='station '+a.state+(selected===a.id?' selected':'');b.style.setProperty('--s',color);b.querySelector('.state span').textContent=word;b.querySelector('.sig').textContent=icon;b.querySelector('.doing').textContent=a.doing.replace('Finished. Waiting for your next message','Ready for your next message').replace('Wants to run: ','Run: ');b.title=a.doing;b.setAttribute('aria-pressed',String(selected===a.id))}
 for(const [id,state] of [['working','working'],['done','done'],['needs','needs_you']])$(id).textContent=all.filter(a=>a.state===state).length;
 for(const r of routes)r.d.querySelector('.arrow').textContent=r.ev?(r.ev.from===r.a?'→':'←'):(r.b==='you'?'!':'◇');
 const a=selected?agents[selected]:null;
 $('rail').textContent=a?'Station':'Exchange';$('type').textContent=a?status[a.state][0]:last?last.kind:'On watch';
 $('source').textContent=a?S.folders.find(f=>f.id===a.folder).name+' / '+a.model+' · '+a.minutes+' min':last?name(last.from)+' → '+name(last.to):'tile-app / '+name('c4')+' · Needs you';
 $('message').textContent=a?a.title+' — '+a.doing:last?last.text:agents.c4.doing;
}
function frame(t){let dirty=false;if(previous<0||t<previous){reset();dirty=true}previous=t;
 while(index<S.events.length&&S.events[index].t<=t){const e=S.events[index++];dirty=true;if(e.kind==='state'){Object.assign(agents[e.agent],{state:e.state,doing:e.doing})}else{last=e;const r=routes.find(r=>(r.a===e.from&&r.b===e.to)||(r.b===e.from&&r.a===e.to));if(r)r.ev=e}}
 if(dirty)paint();document.body.style.setProperty('--spin',(t*300)+'deg');
 for(const r of routes){const p=r.d.querySelector('.pulse'),u=r.ev?(t-r.ev.t)/2.5:2;p.style.display=u>=0&&u<=1?'block':'none';if(u<=1)p.style.left=(100*(r.ev.from===r.a?u:1-u))+'%'}
}
const start=performance.now();let timer;
function tick(){if(document.hidden)return;frame(((performance.now()-start)/1000)%S.loopSeconds);window.MOCK_READY=true;timer=setTimeout(tick,50)}
document.addEventListener('visibilitychange',()=>{clearTimeout(timer);if(!document.hidden)tick()});document.addEventListener('keydown',e=>{if(e.key==='Escape'){selected=null;paint()}});tick();
</script>
</body>
</html>
```

### B. Observation gallery

```html
<!-- mockup: watch-floor-3d.html -->
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Bridge · Watch floor · Gallery</title>
<script src="./scenario.js"></script>
<script type="importmap">{"imports":{"three":"./lib/three.module.js","three/addons/":"./lib/"}}</script>
<style>
*{box-sizing:border-box}body{margin:0;height:100vh;display:grid;grid-template-rows:clamp(48px,7.8vh,68px) 1fr clamp(76px,12vh,106px);overflow:hidden;background:#05090e;color:#edf3f8;font:14px 'Segoe UI',sans-serif}
header,footer,.brand,.summary,.stat,.top,.status,.zone,.you{display:flex;align-items:center}header{padding:0 3%;justify-content:space-between;background:#0c1118;border-bottom:1px solid #34404f;z-index:2}.brand{gap:13px;font-weight:600;font-size:clamp(18px,1.55vw,24px);letter-spacing:-.5px}.mark{width:30px;height:30px;color:#b6e7f7}
.mode,.zone,.top,.time,.source,.rail span,.route,.you{font:600 12px 'Cascadia Mono',Consolas,monospace;letter-spacing:.06em;text-transform:uppercase}.mode{color:#92a9bc;border-left:1px solid #3a4550;padding-left:15px;margin-left:3px}.summary{gap:clamp(16px,3vw,48px)}.stat{gap:8px;color:#b7c5d3;font-size:15px}.stat b{font-size:18px;color:#f5f8fc}.time{font-size:15px;color:#b9c8d6;letter-spacing:.1em}
main{position:relative;overflow:hidden;isolation:isolate;min-height:0;background:linear-gradient(#030813,#0e2336 19%,#07111b 21%)}.sky,.sky:after,.sky:before{position:absolute;inset:0;content:''}.sky{z-index:-3;background-image:radial-gradient(1px 1px at 22% 45%,#d1edff,transparent),radial-gradient(1.5px 1.5px at 70% 16%,#a5d4f7,transparent),radial-gradient(1px 1px at 36% 64%,#bddaf5,transparent);background-size:123px 85px,213px 103px,69px 73px}.sky:before{top:4.5%;left:-9%;width:118%;height:87%;border-radius:50%;border-top:2px solid #abf1ff;background:linear-gradient(#5aa2bb,#163a56 7%,#08131f 16%);box-shadow:0 -3px 17px #61c4f992,inset 0 5px 12px #86e4ff66}.sky:after{background:linear-gradient(90deg,#0006,transparent 18%,transparent 82%,#0006)}canvas{position:absolute;inset:0;width:100%;height:100%;z-index:-2;pointer-events:none}
.zone{position:absolute;transform:translateY(-50%);gap:9px;letter-spacing:.09em;font-size:clamp(12px,1vw,15px);text-shadow:0 2px 4px #000;color:#e1edf5}.zone i{width:17px;height:12px;background:#9ebacf;clip-path:polygon(0 0,40% 0,51% 22%,100% 22%,100% 100%,0 100%)}.zone span{font-size:12px;color:#a5b9cb}
.seat{position:absolute;transform:translateX(-50%);width:26%;height:18.4%;display:flex;flex-direction:column;justify-content:center;gap:clamp(1px,.34vh,4px);padding:0 clamp(9px,1.02vw,16px);border:1px solid #466075;border-top:2px solid #7994a8;background:linear-gradient(110deg,#192837f7,#0e1721f7);box-shadow:0 7px 14px #0008,inset 0 1px #b7d9ec11;border-radius:5px;cursor:pointer;color:inherit;text-align:left;font:inherit}.seat:before{content:'';position:absolute;left:47%;width:6%;height:5px;top:-6px;background:var(--h);clip-path:polygon(25% 0,75% 0,100% 100%,0 100%)}.seat:hover,.seat:focus-visible,.selected{outline:2px solid #b9deef;outline-offset:2px}.top{width:100%;justify-content:space-between;color:var(--h);letter-spacing:.035em}.status{gap:6px;color:var(--s);font:600 clamp(12px,1vw,14px) 'Segoe UI',sans-serif;letter-spacing:0;text-transform:none}.sig{display:inline-grid;place-items:center;width:14px;height:14px;line-height:1;font-size:14px;font-weight:700;font-style:normal;flex:none}.working .sig,.spin{border:2px solid currentColor;border-right-color:transparent;border-radius:50%;transform:rotate(var(--spin,0deg))}.spin{width:14px;height:14px;display:inline-block;color:#cfd7e2}.needs_you{border-color:#ff942f;background:linear-gradient(110deg,#392716,#1a1817);box-shadow:0 0 20px #ff8a1f28}.done{border-top-color:#4ade80}.needs_you .sig,.alert{background:#ff951f;color:#17100a;clip-path:polygon(50% 0,100% 50%,50% 100%,0 50%);width:17px;height:17px;text-align:center;font:bold 13px/17px 'Segoe UI'}
.model{font-size:clamp(17px,1.55vw,23px);font-weight:650;letter-spacing:-.45px;line-height:1.12}.task,.doing{font-size:clamp(12px,1.04vw,15px);line-height:1.24;color:#c3cfdb}.doing{color:#a2b7c8}.needs_you .doing{color:#ffc181}.model,.task,.doing{width:100%;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.route{position:absolute;width:17%;height:36px;transform:translate(-50%,-50%);text-align:center;color:#b6e2f2;letter-spacing:.05em;text-shadow:0 2px 3px #000}.wire{position:absolute;left:0;right:0;top:75%;height:2px;background:#7caabe;box-shadow:0 0 8px #66cfff55}.wire:before,.wire:after{content:'';position:absolute;top:-3px;width:7px;height:7px;border:1px solid #c4ecfb;background:#152431;transform:rotate(45deg)}.wire:before{left:0}.wire:after{right:0}.arrow,.pulse{position:absolute;top:75%;left:50%;transform:translate(-50%,-50%)}.arrow{font:18px/16px 'Segoe UI';background:#162735;padding:0 4px}.pulse{display:none;width:13px;height:6px;background:#ecfdff;border-radius:5px;box-shadow:0 0 11px 4px #64d9ff}.request{width:5%;color:#ffb464}.request .wire,.request .arrow,.request .pulse{top:50%}.request .wire{background:#cf873c}.request .wire:before,.request .wire:after{border-color:#ffb464}.request .pulse{box-shadow:0 0 12px 4px #ff9020;background:#fff0d2}.you{position:absolute;transform:translate(-50%,-50%);flex-direction:column;gap:2px;color:#ffbe76;text-shadow:0 1px 4px #000}.you svg{width:31px;height:31px}
footer{border-top:1px solid #344455;background:#0d141d;padding:0 3%;gap:2.1vw;min-width:0}.rail{width:15%;flex:none;border-right:1px solid #344455;display:grid;gap:6px}.rail b{font-size:clamp(15px,1.35vw,19px)}.rail span{color:#8fa5b7}.source{color:#a6dbee;letter-spacing:.04em;margin-bottom:5px}.message{font-size:clamp(14px,1.2vw,18px);line-height:1.25}.content{min-width:0;flex:1}.right{font-size:12px;color:#9aafbf;text-align:right;white-space:nowrap}.right b{display:block;color:#dbe6ef;font-weight:500;margin-bottom:4px}
@media(max-width:1050px){.mode{display:none}.summary{gap:18px}.stat{font-size:14px}.seat{width:28%;padding:0 8px}.top{letter-spacing:0}.right{display:none}.zone{gap:6px}.route{width:16%}.request{width:5%}.source{margin-bottom:3px}.rail{width:16%}}
</style>
</head>
<body>
<header><div class="brand"><svg class="mark" viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 23V10l13-6 13 6v13M3 16l13-6 13 6M8 25l8-5 8 5M16 11v9"/></svg>Live deck<span class="mode" id="mode">03D / Gallery</span></div><div class="summary"><span class="stat"><i class="spin"></i><b id="working"></b> working</span><span class="stat"><span style="color:#4ade80">✓</span><b id="done"></b> done</span><span class="stat" style="color:#ffaf60"><i class="alert">!</i><b id="needs"></b> needs you</span></div><div class="time" id="clock"></div></header>
<main id="deck"><div class="sky"></div>
<div class="zone" style="left:4%;top:15.7%"><i></i>harbor <span>03</span></div>
<div class="zone" style="left:4%;top:57.7%"><i></i>film-lab <span>02</span></div>
<div class="zone" style="left:68.5%;top:57.7%"><i></i>tile-app <span>01</span></div>
<div class="you" style="left:94%;top:66.8%"><svg viewBox="0 0 32 32" fill="#15212e" stroke="currentColor" stroke-width="1.7"><circle cx="16" cy="16" r="15"/><circle cx="16" cy="12" r="4"/><path d="M7 24Q16 13 25 24"/></svg>You</div>
</main>
<footer><div class="rail"><b id="rail">Exchange</b><span id="type">On watch</span></div><div class="content"><div class="source" id="source"></div><div class="message" id="message"></div></div><div class="right"><b>Station details</b>Select a seat</div></footer>
<script type="module">
import * as T from 'three';
const S=window.SCENARIO,$=id=>document.getElementById(id),deck=$('deck');
const tint={claude:'#e9a379',codex:'#7fd1ae',vibe:'#f08cb8',opencode:'#a2baff'};
const status={working:['Working','#cfd7e2',''],done:['Done','#4ade80','✓'],needs_you:['Needs you','#ffac56','!'],idle:['Ready','#aebbc8','○']};
const roles={chat:'Chat',reviewer:'Review',helper:'Helper'};
const scene=new T.Scene(),camera=new T.OrthographicCamera(-8,8,4,-4,.1,80);
camera.position.set(0,12,16);camera.lookAt(0,0,0);
const sky=new T.HemisphereLight(0xe4f4ff,0x435573,1.7);scene.add(sky);
const sun=new T.DirectionalLight(0xe0f5ff,2.1);sun.position.set(-5,9,5);scene.add(sun);
const rim=new T.DirectionalLight(0x78caff,1.8);rim.position.set(3,4,-7);scene.add(rim);
const geo={box:new T.BoxGeometry(),round:new T.CylinderGeometry(.5,.5,1,16),ball:new T.SphereGeometry(.5,16,10),ring:new T.TorusGeometry(.5,.009,5,48)};
const batches=new Map(),dummy=new T.Object3D();
function part(shape,x,y,z,w,h,d,col,lit=false,rx=0,ry=0,rz=0){
 const key=shape+(lit?'L':'M');if(!batches.has(key))batches.set(key,{shape,lit,items:[]});
 dummy.position.set(x,y,z);dummy.scale.set(w,h,d);dummy.rotation.set(rx,ry,rz);dummy.updateMatrix();batches.get(key).items.push([dummy.matrix.clone(),new T.Color(col)]);
}
const box=(...args)=>part('box',...args),cyl=(...args)=>part('round',...args),ball=(...args)=>part('ball',...args);
const zAt=(v,y=0)=>((v-.5)*8+.8*y)/.6;
const dark='#101b28',steel='#2a3b4b',trim='#587080',light='#a0dcee',ivory='#d5e2e8';
// The split deck drops 0.3 world units at the front of the first bank.
function bank(x,w,v,y){
 const back=zAt(v,y),front=zAt(v+.39,y),mid=(front+back)/2,D=front-back;
 box(x,y-.16,mid,w,.32,D,steel);box(x,y+.005,mid,w-.08,.018,D-.08,'#162330');
 box(x,y-.14,front+.02,w-.04,.2,.07,dark);box(x,y-.06,front+.06,w-.12,.028,.025,trim);
 for(let j=0;j<Math.floor(w/.67);j++)box(x-w/2+.36+j*.67,y-.14,front+.064,.36,.026,.014,j%3===0?light:'#354a58',true);
 for(let j=1;j<Math.floor(w/.64);j++)box(x-w/2+j*.64,y+.017,mid,.009,.008,D-.12,'#273a48');
 for(let j=1;j<8;j++)box(x,y+.018,back+D*j/8,w-.12,.007,.011,'#283c4b');
 for(const sign of [-1,1]){const edge=x+sign*(w/2-.065);box(edge,y+.045,mid,.1,.09,D,'#405563');box(edge,y+.098,mid,.023,.01,D*.88,'#7eb4c8',true)}
}
bank(0,15.94,.124,0);bank(-2.72,10.47,.544,-.3);bank(5.27,5.38,.544,-.3);
// Forward window sill and structural ribs, with small inset strip lights.
const sill=zAt(.124);box(0,.055,sill-.06,16.5,.16,.23,steel);box(0,.145,sill-.025,15.8,.025,.028,light,true);
for(const x of [-7.5,-4.5,4.5,7.5]){
 const lean=Math.sign(x)*-.24;box(x,.79,sill-.37,.29,1.92,.45,steel,false,-.18,0,lean);
 box(x,.79,sill-.125,.065,1.85,.032,trim,false,-.18,0,lean);
 box(x,.12,sill,.58,.22,.35,dark);box(x,.243,sill,.4,.025,.12,trim);
}
for(const x of [-7.83,7.83])for(let j=0;j<16;j++){
 const y=j<8?0:-.3,z=zAt((j<8?.18:.60)+(j%8)*.043,y);
 box(x,y+.09,z,.18,.15,.4,steel);box(x,y+.17,z,.09,.012,.23,j%3?'#506677':light,true);
}
function attendant(x,y,z,c){
 const B=(dx,dy,dz,w,h,d,color,lit=false,rx=0,ry=0,rz=0)=>box(x+dx,y+dy,z+dz,w,h,d,color,lit,rx,ry,rz);
 const C=(dx,dy,dz,w,h,d,color,lit=false)=>cyl(x+dx,y+dy,z+dz,w,h,d,color,lit);
 const E=(dx,dy,dz,w,h,d,color,lit=false)=>ball(x+dx,y+dy,z+dz,w,h,d,color,lit);
 C(0,.03,0,2.38,.045,1.97,'#0a141f');C(0,.066,0,2.17,.035,1.81,'#263948');
 part('ring',x,y+.094,z,2.23,1.86,2.23,'#668796',true,Math.PI/2);
 C(0,.15,-.1,.95,.16,.82,dark);C(0,.26,-.12,.39,.24,.39,trim);
 B(0,.58,-.34,.68,.72,.22,dark);B(0,.85,-.348,.53,.14,.25,trim);
 E(0,.58,-.075,.56,.6,.42,'#b9cbd7');B(0,.61,.126,.23,.12,.04,dark);B(0,.61,.152,.15,.033,.018,c,true);
 C(0,.826,-.07,.24,.15,.24,steel);E(0,1.02,-.09,.69,.59,.61,ivory);
 E(0,1.035,.09,.608,.395,.317,'#0b1a27');E(0,1.08,.134,.53,.22,.215,'#172d3e');
 for(const s of [-1,1]){
 E(s*.108,1.073,.24,.045,.092,.035,'#bcf5ff',true);
 E(s*.324,1.025,-.07,.15,.295,.265,steel);E(s*.365,1.025,-.066,.094,.206,.177,c,true);
 E(s*.305,.645,.008,.205,.234,.2,ivory);B(s*.364,.572,.16,.143,.14,.396,'#9cb4c2',false,.27,-s*.22);
 E(s*.4,.544,.339,.165,.14,.19,dark);
 // Angled instrument wings.
 B(s*.722,.304,.18,.55,.38,.36,steel,false,0,-s*.39);
 B(s*.722,.521,.18,.57,.074,.39,dark,false,.12,-s*.39);
 B(s*.724,.571,.173,.452,.018,.24,'#274e63',true,.12,-s*.39);
 B(s*.724,.59,.179,.335,.012,.032,c,true,.12,-s*.39);
 for(let k=0;k<3;k++)B(s*(.585+k*.106),.47,.415,.059,.045,.04,k===1?c:trim,true);
 }
 B(0,.28,.484,1.12,.37,.39,steel);B(0,.476,.478,1.18,.066,.416,dark);
 B(0,.521,.473,.942,.02,.288,'#183d51',true);B(0,.534,.44,.74,.01,.037,c,true);
 B(0,.301,.687,1.02,.12,.026,dark);B(0,.313,.706,.58,.026,.012,c,true);
 for(let j=0;j<7;j++)B(-.36+j*.12,.539,.53,.081,.013,.028,j%3?trim:light,true);
}
S.agents.forEach((a,i)=>{const y=i<3?0:-.3;attendant((i%3-1)*5.12,y,zAt(i<3?.305:.725,y),tint[a.harness])});
for(const {shape,lit,items} of batches.values()){
 const mat=lit?new T.MeshBasicMaterial():new T.MeshStandardMaterial({roughness:.76,metalness:.18});
 const m=new T.InstancedMesh(geo[shape],mat,items.length);items.forEach(([matrix,color],i)=>{m.setMatrixAt(i,matrix);m.setColorAt(i,color)});m.frustumCulled=false;scene.add(m);
}
let renderer,lost=false,redraw=true;
try{
 renderer=new T.WebGLRenderer({alpha:true,antialias:true,powerPreference:'low-power'});renderer.setPixelRatio(1);renderer.setClearColor(0x000000,0);deck.prepend(renderer.domElement);
 renderer.domElement.addEventListener('webglcontextlost',e=>{e.preventDefault();lost=true;$('mode').textContent='Graphics paused'});
 renderer.domElement.addEventListener('webglcontextrestored',()=>{lost=false;redraw=true;$('mode').textContent='03D / Gallery'});
}catch(e){$('mode').textContent='Graphics unavailable';console.warn('WebGL unavailable',e)}
function render(){if(document.hidden||!renderer||lost||!redraw)return;renderer.setSize(deck.clientWidth,deck.clientHeight,false);renderer.render(scene,camera);redraw=false}
new ResizeObserver(()=>{redraw=true}).observe(deck);
const seats={},routes=[];let selected=null,agents,last,index,previous=-1;
$('clock').textContent=S.clock;
S.agents.forEach((a,i)=>{
 const b=document.createElement('button');b.className='seat';b.style.left=(18+32*(i%3))+'%';b.style.top=(i<3?32.6:74.6)+'%';b.style.setProperty('--h',tint[a.harness]);
 b.innerHTML='<span class="top"><span></span><span class="status"><i class="sig"></i><span></span></span></span><span class="model"></span><span class="task"></span><span class="doing"></span>';
 b.firstElementChild.firstElementChild.textContent=a.harness+' · '+roles[a.kind];b.querySelector('.model').textContent=a.model;b.querySelector('.task').textContent=a.title;
 b.onclick=()=>{selected=selected===a.id?null:a.id;paint()};deck.append(b);seats[a.id]=b;
});
function route(a,b,x,y,label){const d=document.createElement('div');d.className='route'+(b==='you'?' request':'');d.style.left=x+'%';d.style.top=y+'%';d.innerHTML='<div class="wire"></div><span class="label"></span><span class="arrow"></span><i class="pulse"></i>';d.querySelector('.label').textContent=label;deck.append(d);routes.push({a,b,d,ev:null})}
route('c1','r1',34,24.5,'Review · 2/3');route('c3','h1',34,66.5,'Helper');route('c4','you',89.5,66.8,'');
function reset(){agents=Object.fromEntries(S.agents.map(a=>[a.id,{...a}]));last=null;index=0;routes.forEach(r=>r.ev=null)}
function name(id){return id==='you'?S.you.name:agents[id].model}
function paint(){
 const all=Object.values(agents);
 for(const a of all){const b=seats[a.id],[word,color,icon]=status[a.state];b.className='seat '+a.state+(selected===a.id?' selected':'');b.style.setProperty('--s',color);b.querySelector('.status span').textContent=word;b.querySelector('.sig').textContent=icon;b.querySelector('.doing').textContent=a.doing.replace('Finished. Waiting for your next message','Ready for your next message').replace('Wants to run: ','Run: ');b.title=a.doing;b.setAttribute('aria-pressed',String(selected===a.id))}
 for(const [id,state] of [['working','working'],['done','done'],['needs','needs_you']])$(id).textContent=all.filter(a=>a.state===state).length;
 for(const r of routes)r.d.querySelector('.arrow').textContent=r.ev?(r.ev.from===r.a?'→':'←'):(r.b==='you'?'!':'◇');
 const a=selected?agents[selected]:null;
 $('rail').textContent=a?'Station':'Exchange';$('type').textContent=a?status[a.state][0]:last?last.kind:'On watch';
 $('source').textContent=a?S.folders.find(f=>f.id===a.folder).name+' / '+a.model+' · '+a.minutes+' min':last?name(last.from)+' → '+name(last.to):'tile-app / '+name('c4')+' · Needs you';
 $('message').textContent=a?a.title+' — '+a.doing:last?last.text:agents.c4.doing;
}
function frame(t){let dirty=false;if(previous<0||t<previous){reset();dirty=true}previous=t;
 while(index<S.events.length&&S.events[index].t<=t){const e=S.events[index++];dirty=true;if(e.kind==='state'){Object.assign(agents[e.agent],{state:e.state,doing:e.doing})}else{last=e;const r=routes.find(r=>(r.a===e.from&&r.b===e.to)||(r.b===e.from&&r.a===e.to));if(r)r.ev=e}}
 if(dirty)paint();document.body.style.setProperty('--spin',(t*300)+'deg');
 for(const r of routes){const p=r.d.querySelector('.pulse'),u=r.ev?(t-r.ev.t)/2.5:2;p.style.display=u>=0&&u<=1?'block':'none';if(u<=1)p.style.left=(100*(r.ev.from===r.a?u:1-u))+'%'}
}
const start=performance.now();let timer;
function tick(){if(document.hidden)return;frame(((performance.now()-start)/1000)%S.loopSeconds);render();window.MOCK_READY=true;timer=setTimeout(tick,50)}
document.addEventListener('visibilitychange',()=>{clearTimeout(timer);if(!document.hidden){redraw=true;tick()}});document.addEventListener('keydown',e=>{if(e.key==='Escape'){selected=null;paint()}});tick();
</script>
</body>
</html>
```
