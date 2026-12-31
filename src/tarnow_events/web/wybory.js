"use strict";
/* /wybory/: the district and polling place an address votes in, and the constituencies (wybory.py). The data: web/wybory/. */
/*__SPRING__*/
/*__MOTYW__*/
const Q=new URLSearchParams(location.search);
document.fonts?.load('20px "Material Symbols Rounded"').finally(()=>document.documentElement.classList.add("icons"));
fetch(document.body.dataset.json).then(r=>r.json()).then(DANE=>{
const $=s=>document.querySelector(s),H=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const O=DANE.obw,BY=Object.fromEntries(O.map(o=>[o.id,o])),GM=DANE.gm,CITY="126301",GS=Object.keys(GM).sort((a,b)=>(b===CITY)-(a===CITY)||GM[a].n.localeCompare(GM[b].n,"pl")),PW=DANE.pow;
const SENAT={35:["1204","1216","1263"],34:["1201","1202","1214","1219"]},nameP=k=>k==="1263"?"miasto Tarnów":PW[k][0];
const COL=["#3d7dca","#e08a2e","#3f9d6b","#b9529a","#8a6fd1","#c9574b","#2f9aa0"],fold=s=>s.toLowerCase().replace(/ł/g,"l").normalize("NFD").replace(/[\u0300-\u036f]/g,"");
// the council's electoral districts and who was elected in each: /jak-kto-glosowal/ makes the file for the council in office
// (rada/okregi.py). Without it, or when the new council's districts are not known yet, nothing is said about them.
let RADA=null,ro=0;const KR=["#3d7dca","#3f9d6b","#8a6fd1","#c9574b"],NR=()=>Object.keys(RADA.okr).map(Number),okrRady=o=>RADA&&o.g===CITY?NR().find(n=>RADA.okr[n].obw.includes(o.n)):0;
const rada=fetch("/jak-kto-glosowal/okregi.json").then(r=>r.ok?r.json():null).then(d=>{const t=d?.kad?.[d.teraz];if(t){RADA={...t,n:d.teraz};$('.wy-tab [data-m="rada"]').hidden=false;if(sel)$("#wyn").innerHTML=card(BY[sel]);}}).catch(()=>0);
let mode="obw",sel=0,me=null,map=null,sug=[],cur=-1;
const phone=()=>innerWidth<=800;
// ---------- the address ----------
// Every place of the county; its house numbers come with the municipality's own file (adr/<teryt>.js) once it is needed.
const adr={},wait={};
const load=g=>wait[g]||=fetch(`/wybory/adr/${g}.json?v=${document.body.dataset.v}`).then(r=>r.json()).then(v=>{adr[g]=v;}).catch(e=>{delete wait[g];throw e;});
const ST=DANE.idx.map(([g,l,s])=>({g,l,s,k:l+"|"+s,t:s?(g===CITY?s:`${l}, ${s}`):l,w:fold(s||l).split(/[\s-]+/),o:fold([l,GM[g].n].join(" ")).split(/[\s-]+/)}));
const nat=(a,b)=>a.localeCompare(b,"pl",{numeric:true}),sub=x=>x.g===CITY?"Tarnów":GM[x.g].n;
async function find(q){
  const m=fold(q).replace(/^(ul|al|os|pl)\.?\s+/,"").trim().split(/[\s,]+/).filter(Boolean); if(!m.length)return[];
  const hit=ws=>ST.filter(x=>ws.every(w=>x.w.some(y=>y.startsWith(w))||x.o.some(y=>y.startsWith(w)))&&ws.some(w=>x.w.some(y=>y.startsWith(w))))
    .sort((a,b)=>ws.filter(w=>b.w.includes(w)).length-ws.filter(w=>a.w.includes(w)).length||(b.g===CITY)-(a.g===CITY)||!!a.s-!!b.s||a.w.length-b.w.length||a.t.localeCompare(b.t,"pl"));
  const last=m.at(-1),all=hit(m); if(all.length)return all.slice(0,8);
  if(!/^\d/.test(last)||m.length<2)return[];
  const base=hit(m.slice(0,-1)).slice(0,6); await Promise.all([...new Set(base.map(x=>x.g))].map(load));
  return base.flatMap(x=>Object.keys(adr[x.g][x.k]).filter(n=>fold(n).startsWith(last)).sort(nat).slice(0,8).map(n=>({...x,n,t:x.t+" "+n}))).sort((a,b)=>(fold(b.n)===last)-(fold(a.n)===last)).slice(0,8);
}
const inp=$("#q"),box=$("#sug");
let turn=0;
async function suggest(){ $("#qx").hidden=!inp.value; const my=++turn; let got; try{got=await find(inp.value);}catch{if(my===turn){sug=[];box.innerHTML="<li><span>Nie udało się wczytać adresów. Sprawdź połączenie i spróbuj ponownie.</span></li>";box.hidden=false;}return;} if(my!==turn)return; sug=got; cur=-1; const q=inp.value.trim();
  box.innerHTML=sug.map((x,i)=>`<li role="option" data-i="${i}"><b>${H(x.t)}</b><small>${H(sub(x))}${x.n?(adr[x.g][x.k][x.n][0]?", obwód "+adr[x.g][x.k][x.n][0]:""):", dopisz numer"}</small></li>`).join("")||(q.length>2?`<li><span>Nie ma takiego adresu w Tarnowie ani w powiecie</span></li>`:"");
  box.hidden=!box.innerHTML; inp.setAttribute("aria-expanded",!box.hidden); }
function pick(x){ if(!x)return; if(!x.n){inp.value=(x.g===CITY?x.s:[x.l,x.s].filter(Boolean).join(", "))+" ";load(x.g).catch(()=>{});inp.focus();return suggest();}
  turn++; inp.value=x.t; box.hidden=true; $("#qx").hidden=false; const[n,lo,la]=adr[x.g][x.k][x.n]; me={t:x.t,at:[lo,la],id:n?x.g+"-"+n:0,g:x.g}; setMode("obw",false); n?show(me.id):none(); }
inp.addEventListener("input",suggest); inp.addEventListener("focus",()=>inp.value&&!me&&suggest());
inp.addEventListener("keydown",e=>{ if(e.key==="ArrowDown"||e.key==="ArrowUp"){e.preventDefault();cur=(cur+(e.key==="ArrowDown"?1:-1)+sug.length)%sug.length;[...box.children].forEach((l,i)=>l.classList.toggle("on",i===cur));}
  else if(e.key==="Enter")pick(sug[Math.max(cur,0)]); else if(e.key==="Escape")box.hidden=true; else me=null; });
const dist=(a,b)=>{const k=Math.cos(50*Math.PI/180)*111320;return Math.hypot((a[0]-b[0])*k,(a[1]-b[1])*111320);};
const far=m=>m<950?Math.round(m/50)*50+"\u00a0m":(m/1000).toFixed(1).replace(".",",")+"\u00a0km";
// ---------- a district ----------
function card(o){ const mine=me&&me.id===o.id,same=O.filter(x=>x.g===o.g&&x.lok===o.lok&&x.adr===o.adr&&x.n!==o.n).map(x=>x.n);
  return `<section class="wy-card"><button class="wy-x" data-x aria-label="Zamknij"><span class="ms">close</span></button><div class="wy-nr"><small>${mine?"Twój obwód":"Obwód nr"}</small><b>${o.n}</b></div>
  <div><h2>${H(o.lok)}</h2><p>${H(o.adr)}, ${o.kod} ${H(o.pocz)}</p><p class="m">${o.g===CITY?"":`${H(GM[o.g].n[0].toUpperCase()+GM[o.g].n.slice(1))}. `}${mine&&o.at?`${H(me.t)}: w linii prostej ${far(dist(me.at,o.at))}.`:""}${same.length?` W tym samym budynku głosuje też obwód ${same.join(" i ")}.`:""}</p>${o.ok?`<p class="wy-acc"><span class="ms">accessible</span>Przystosowany dla osób z niepełnosprawnością</p>`:""}</div>
  ${o.at?`<div class="wy-two">`:""}<a class="wy-go" target="_blank" rel="noopener" href="https://www.google.com/maps/dir/?api=1&destination=${o.at?o.at[1]+","+o.at[0]:encodeURIComponent(`${o.lok}, ${o.adr}, ${o.kod} ${o.pocz}`)}${mine?`&origin=${me.at[1]},${me.at[0]}`:""}&travelmode=walking"><span class="ms">directions</span>${o.at?"Trasa":"Trasa do lokalu"}</a>${o.at?`<a class="wy-go wy-sv" target="_blank" rel="noopener" href="https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=${o.at[1]},${o.at[0]}"><svg class="svi" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="4.6" r="3.1"/><path d="M8 9.6c0-1 .8-1.7 1.7-1.7h4.6c.9 0 1.7.7 1.7 1.7v4.3h-1.6v4.3H9.6v-4.3H8z"/><path d="M6.6 16.3C3.9 16.9 2.4 18 2.4 19.2c0 1.9 4.3 3.3 9.6 3.3s9.6-1.4 9.6-3.3c0-1.2-1.5-2.3-4.2-2.9" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>Street View</a></div>`:""}
  <div class="wy-ok">${okrRady(o)?`<button data-m="rada" data-r="${okrRady(o)}" class="wr-ok">Rada Miejska<b>okręg nr ${okrRady(o)}: ${H(RADA.okr[okrRady(o)].gdzie)}</b></button>`:""}<button data-m="sejm">Sejm<b>okręg nr 15</b></button><button data-m="senat">Senat<b>okręg nr 35</b></button></div>
  <details><summary>Granice obwodu</summary><p>${H(o.ul)}</p></details></section>`; }
function none(){ sel=0; $("#wyn").innerHTML=`<section class="wy-card" style="grid-template-columns:1fr"><button class="wy-x" data-x aria-label="Zamknij"><span class="ms">close</span></button><div><h2>${H(me.t)}</h2><p>Oficjalny wykaz nie podaje obwodu dla tego numeru. Sprawdź go w aplikacji mObywatel albo w ${me.g===CITY?"Urzędzie Miasta":"urzędzie gminy"}.</p></div></section>`; paint(); map?.flyTo({center:me.at,zoom:15.5}); }
function show(n){ const o=BY[n]; sel=n; if(me&&me.id!==n)me=null; $("#wyn").innerHTML=card(o); paint(); document.querySelectorAll(".cp-row").forEach(r=>r.classList.toggle("on",r.dataset.n.split(",").includes(String(n)))); openG(o.g); $(".cp-side").scrollTo?.({top:0,behavior:"smooth"});
  if(map){const b=new maplibregl.LngLatBounds();o.G.flat(2).forEach(p=>b.extend(p));if(o.at)b.extend(o.at);if(me)b.extend(me.at);map.fitBounds(b,{padding:phone()?36:90,maxZoom:16,duration:700});} }
const close=()=>{sel=0;me=null;inp.value="";$("#qx").hidden=true;$("#wyn").innerHTML="";paint();document.querySelectorAll(".cp-row.on").forEach(r=>r.classList.remove("on"));home();};
// ---------- the list ----------
function draw(){ document.querySelectorAll(".wy-tab button").forEach(b=>b.setAttribute("aria-pressed",b.dataset.m===mode)); const L=$("#lst"); L.classList.toggle("obw",mode==="obw");
  if(mode==="obw")L.innerHTML=`<h3 class="cp-y">Lokale w gminach</h3>`+GS.map(k=>{const g={};for(const o of O)if(o.g===k)(g[o.lok+"|"+o.adr]||=[]).push(o);const n=Object.keys(g).length,x=DANE.inne.filter(i=>i.g===k);
      return `<details class="wy-g" data-g="${k}"><summary><b>${H(GM[k].n[0].toUpperCase()+GM[k].n.slice(1))}</b><small>${n} ${n%10>1&&n%10<5&&(n%100<12||n%100>14)?"lokale":"lokali"}</small></summary>`+Object.values(g).map(v=>`<button class="cp-row" data-n="${v.map(o=>o.id)}"><span class="wy-n">${v.map(o=>`<i>${o.n}</i>`).join("")}</span><span><b>${H(v[0].lok)}</b><small>${H(v[0].adr)}</small></span></button>`).join("")
        +(x.length?`<p class="cp-src">Osobne obwody tylko dla przebywających na miejscu (wybory 2025): ${H(x.map(i=>i.lok).join("; "))}.</p>`:"")+`</details>`;}).join("")
      +`<p class="cp-src">Źródła: Państwowa Komisja Wyborcza, obwody z wyborów 2025, oraz postanowienia Komisarza Wyborczego w Tarnowie I z 6 marca 2025 (miasto) i 17 grudnia 2026 (Pleśna, Wierzchosławice). Adresy i granice gmin: GUGiK. Granice obwodów na mapie wyznaczone według adresów. Przed wyborami lokale mogą się zmienić.</p>`;
  else if(mode==="rada")L.innerHTML=`<div class="wr-l">${NR().map(n=>{const o=RADA.okr[n];return `<section class="wr-o" style="--k:${KR[(n-1)%4]}"><button data-r="${n}" aria-expanded="${n===ro}"><i>${n}</i><span><b>Okręg ${n}</b><small>${H(o.gdzie)}</small></span></button>${n===ro?`<div class="wr-k">${o.kto.map(r=>`<a href="/jak-kto-glosowal/radni/${r.s}/">${r.foto?`<img src="/jak-kto-glosowal/foto/${r.foto}" alt="">`:""}<span>${H(r.n)}<small>${H(r.k)}</small></span></a>`).join("")}</div>`:""}</section>`;}).join("")}</div><p class="cp-src">Osoby zasiadające w Radzie Miejskiej w kadencji ${RADA.n.replace("-","–")}. Źródło: ${H(RADA.zr)}. Granice wyznaczone według adresów.</p>`;
  else if(mode==="sejm")L.innerHTML=`<section class="wy-reg"><h2>Sejm: okręg nr 15</h2><p>Wybieramy tu <b>9 posłów</b>. Głos oddajesz na jednego kandydata z jednej listy.</p><p>Powiaty: bocheński, brzeski, dąbrowski, proszowicki, tarnowski i wielicki oraz miasto Tarnów.</p></section><p class="cp-src">Źródło: Kodeks wyborczy, załącznik nr 1 (Dz.U. 2026 poz. 1261). Granice: GUGiK.</p>`;
  else L.innerHTML=`<section class="wy-reg"><h2>Senat: okręg nr 35</h2><p>Wybieramy <b>jednego senatora</b>.</p><p>Miasto Tarnów oraz powiaty tarnowski i dąbrowski.</p></section><section class="wy-reg o"><h2>Obok: okręg nr 34</h2><p>Powiaty bocheński, brzeski, proszowicki i wielicki.</p></section><p class="cp-src">Źródło: Kodeks wyborczy, załącznik nr 2 (Dz.U. 2026 poz. 1261). Granice: GUGiK.</p>`; }
const openG=k=>document.querySelectorAll(".wy-g").forEach(d=>d.open=d.dataset.g===k);
const bounds=a=>{const b=new maplibregl.LngLatBounds();a.flat(Infinity).forEach((v,i,l)=>i%2||b.extend([v,l[i+1]]));return b;};
function home(){ map?.fitBounds(mode==="rada"?bounds((ro?[ro]:NR()).map(n=>RADA.okr[n].c)):mode==="obw"?bounds(O.map(o=>o.G)):bounds(Object.values(PW).map(p=>p[1])),{padding:phone()?14:36,duration:700}); }
function setMode(m,fly=true){ if(m==="rada"&&!RADA)m="obw"; if(m!=="rada")ro=0; mode=m; draw(); paint(); if(fly)sel&&m==="obw"?show(sel):home(); }
document.addEventListener("click",e=>{ const t=e.target,m=t.closest("[data-m]"),r=t.closest(".cp-row"),gs=t.closest(".wy-g>summary"),l=t.closest("#sug li");
  if(l)return pick(sug[l.dataset.i]); if(!t.closest(".wy-q"))box.hidden=true; if(t.closest("#qx")){close();return inp.focus();}
  if(t.closest("[data-r]")){const n=+t.closest("[data-r]").dataset.r;ro=mode==="rada"&&ro===n?0:n;setMode("rada");if(phone()&&m)$(".cp-map").scrollIntoView({behavior:"smooth"});return;} if(gs){const d=gs.parentElement;if(!d.open)map?.fitBounds(bounds(GM[d.dataset.g].G),{padding:phone()?14:40,duration:700});} else if(m){setMode(m.dataset.m);if(phone())$(".cp-map").scrollIntoView({behavior:"smooth"});} else if(r){const ns=r.dataset.n.split(",");if(phone())$(".cp-hd").scrollIntoView({behavior:"smooth"});show(ns[(ns.indexOf(sel)+1)%ns.length]);} else if(t.closest("[data-x]"))close(); });
// ---------- the next election: from the official journal (wybory.py); until the 2027 one is announced, what the constitution says ----------
{const day=s=>new Date(s+"T12:00"),long=s=>day(s).toLocaleDateString("pl",{weekday:"long",day:"numeric",month:"long",year:"numeric"}),now=new Date().toLocaleDateString("sv",{timeZone:"Europe/Warsaw"}),stan=document.body.dataset.stan,
  e=JSON.parse(document.body.dataset.next).find(x=>x.end>=now),p=$("#wyb p");
  if(e){const second=now>e.d;p.innerHTML=`<b>${H(e.n)}: ${second?"ewentualna druga tura "+long(e.end):long(e.d)}</b>${e.at>stan?`Lokale według stanu na ${day(stan).toLocaleDateString("pl",{day:"numeric",month:"long",year:"numeric"})}. Przed głosowaniem sprawdź swój także w obwieszczeniu gminy lub w mObywatelu.`:"Głosujemy w lokalu przypisanym do adresu."}`;$("#wyb").hidden=false;}
  else if(now<="2027-11-11"){p.innerHTML="<b>Wybory do Sejmu i Senatu: jesień 2027</b>Najpóźniej 11 listopada 2027. Dokładną datę ogłosi Prezydent.";$("#wyb").hidden=false;}}
draw();
// ---------- the map ----------
if(!window.maplibregl)return;  // the search and the list work without the map
map=new maplibregl.Map({container:"cpMap",style:pageTheme.style(),center:[20.95,49.98],zoom:9.4,attributionControl:{compact:true},cooperativeGestures:phone(),locale:pageTheme.words}); window.cpMap=map; pageTheme.follow(map);
map.addControl(new maplibregl.NavigationControl({showCompass:false}),"bottom-right");
const OL=["o-f","o-l","g-l","o-s","o-n","g-n","o-p"],RL=["r-f","r-l","r-n"];
function paint(){ if(!map?.getLayer("r-n"))return; const o=mode==="obw",rd=mode==="rada";
  if(RADA&&!map.getLayer("w-n"))okregiRady(); if(map.getLayer("w-n")){["w-f","w-l","w-s","w-n"].forEach(l=>map.setLayoutProperty(l,"visibility",rd?"visible":"none")); map.setPaintProperty("w-f","fill-opacity",ro?["case",["==",["get","n"],ro],.5,.13]:.34); map.setFilter("w-s",["==",["get","n"],ro]);}
 
  OL.forEach(l=>map.setLayoutProperty(l,"visibility",o?"visible":"none")); RL.forEach(l=>map.setLayoutProperty(l,"visibility",o||rd?"none":"visible"));
  map.setPaintProperty("o-f","fill-opacity",sel?["case",["==",["get","id"],sel||""],.5,.13]:.34); map.setFilter("o-s",["==",["get","id"],sel||""]);
  map.setPaintProperty("r-f","fill-color",mode==="senat"?["case",["get","s35"],COL[0],COL[1]]:COL[0]);
  map.getSource("me").setData({type:"FeatureCollection",features:me?[{type:"Feature",properties:{},geometry:{type:"Point",coordinates:me.at}},{type:"Feature",properties:{},geometry:{type:"LineString",coordinates:[me.at,...(me.id?[BY[me.id].at||me.at]:[me.at])]}}]:[]}); }
function okregiRady(){ const DARK=pageTheme.dark(),ink=DARK?"#fff":"#1c1b1a",halo=DARK?"#1c1b1a":"#fff",fc=f=>({type:"geojson",data:{type:"FeatureCollection",features:f}}),F=(p,t,c)=>({type:"Feature",properties:p,geometry:{type:t,coordinates:c}});
  map.addSource("w",fc(NR().map(n=>F({n,c:KR[(n-1)%4]},"MultiPolygon",RADA.okr[n].c)))); map.addSource("wn",fc(NR().map(n=>F({t:"Okręg "+n},"Point",RADA.okr[n].lb))));
  map.addLayer({id:"w-f",type:"fill",source:"w",paint:{"fill-color":["get","c"],"fill-opacity":.34}},"me-l"); map.addLayer({id:"w-l",type:"line",source:"w",paint:{"line-color":["get","c"],"line-width":2.4}},"me-l"); map.addLayer({id:"w-s",type:"line",source:"w",filter:["==",["get","n"],0],paint:{"line-color":ink,"line-width":4}},"me-l");
  map.addLayer({id:"w-n",type:"symbol",source:"wn",layout:{"text-field":["get","t"],"text-font":["Noto Sans Bold"],"text-size":["interpolate",["linear"],["zoom"],11,15,14,22]},paint:{"text-color":ink,"text-halo-color":halo,"text-halo-width":2.5}}); }
map.on("style.load",()=>{  // again after each change of the theme
  const DARK=pageTheme.dark();
  for(const l of map.getStyle().layers)if(/^poi/.test(l.id))map.setLayoutProperty(l.id,"visibility","none");
  if(!DARK)for(const[id,p]of Object.entries(SPRING))if(map.getLayer(id))for(const[k,v]of Object.entries(p))map.setPaintProperty(id,k,v);
  const fc=f=>({type:"geojson",data:{type:"FeatureCollection",features:f}}),F=(p,t,c)=>({type:"Feature",properties:p,geometry:{type:t,coordinates:c}}),ink=DARK?"#fff":"#1c1b1a",halo=DARK?"#1c1b1a":"#fff";
  map.addSource("o",fc(O.map(o=>F({id:o.id,n:o.n,c:COL[o.c]},"MultiPolygon",o.G)))); map.addSource("ol",fc(O.map(o=>F({id:o.id,n:o.n},"Point",o.lb))));
  map.addSource("op",fc(Object.values(O.filter(o=>o.at).reduce((a,o)=>((a[o.at]||=F({id:o.id},"Point",o.at)),a),{})))); map.addSource("r",fc(Object.entries(PW).map(([k,p])=>F({k,t:nameP(k),s35:SENAT[35].includes(k)},"MultiPolygon",p[1])))); map.addSource("me",fc([])); map.addSource("g",fc(GS.map(k=>F({t:k===CITY?"Tarnów":GM[k].n},"MultiPolygon",GM[k].G))));
  map.addLayer({id:"r-f",type:"fill",source:"r",paint:{"fill-color":COL[0],"fill-opacity":.32}}); map.addLayer({id:"r-l",type:"line",source:"r",paint:{"line-color":ink,"line-width":1.6}});
  map.addLayer({id:"o-f",type:"fill",source:"o",paint:{"fill-color":["get","c"],"fill-opacity":.34}}); map.addLayer({id:"o-l",type:"line",source:"o",paint:{"line-color":["get","c"],"line-width":1.8}}); map.addLayer({id:"g-l",type:"line",source:"g",paint:{"line-color":ink,"line-width":["interpolate",["linear"],["zoom"],9,1.4,13,2.6],"line-opacity":.75}}); map.addLayer({id:"o-s",type:"line",source:"o",filter:["==",["get","id"],""],paint:{"line-color":ink,"line-width":4}});
  map.addLayer({id:"me-l",type:"line",source:"me",filter:["==",["geometry-type"],"LineString"],paint:{"line-color":ink,"line-width":3,"line-dasharray":[1,1.6]}});
  map.addLayer({id:"o-p",type:"circle",source:"op",minzoom:11.4,paint:{"circle-color":"#fff","circle-radius":["interpolate",["linear"],["zoom"],12.4,4,16,9],"circle-stroke-color":"#1c1b1a","circle-stroke-width":["interpolate",["linear"],["zoom"],12.4,2.5,16,5]}});
  map.addLayer({id:"o-n",type:"symbol",source:"ol",minzoom:10.6,layout:{"text-field":["to-string",["get","n"]],"text-font":["Noto Sans Bold"],"text-size":["interpolate",["linear"],["zoom"],11,12,15,24],"text-padding":1},paint:{"text-color":ink,"text-halo-color":halo,"text-halo-width":2}});
  map.addLayer({id:"g-n",type:"symbol",source:"g",maxzoom:10.6,layout:{"text-field":["get","t"],"text-font":["Noto Sans Bold"],"text-size":13,"text-max-width":8},paint:{"text-color":ink,"text-halo-color":halo,"text-halo-width":2}});
  map.addLayer({id:"me-p",type:"circle",source:"me",filter:["==",["geometry-type"],"Point"],paint:{"circle-color":COL[5],"circle-radius":9,"circle-stroke-color":"#fff","circle-stroke-width":3}});
  map.addLayer({id:"r-n",type:"symbol",source:"r",layout:{"text-field":["get","t"],"text-font":["Noto Sans Bold"],"text-size":14},paint:{"text-color":ink,"text-halo-color":halo,"text-halo-width":2}});
  paint();
});
map.on("click",e=>{ if(mode==="rada"){const k=map.queryRenderedFeatures(e.point,{layers:["w-f"]})[0];if(k){ro=k.properties.n;draw();paint();home();}return;} const f=map.queryRenderedFeatures(e.point,{layers:[mode==="obw"?"o-f":"r-f"]})[0]; if(!f)return; if(mode==="obw")show(f.properties.id); else{const p=f.properties;new maplibregl.Popup({closeButton:false}).setLngLat(e.lngLat).setHTML(`${p.t}<br>${mode==="sejm"?"Sejm: okręg nr 15":"Senat: okręg nr "+(p.s35?35:34)}`).addTo(map);} });
for(const l of["o-f","r-f","w-f"]){map.on("mouseenter",l,()=>map.getCanvas().style.cursor="pointer");map.on("mouseleave",l,()=>map.getCanvas().style.cursor="");}
map.once("load",()=>{ home(); if(Q.get("a"))find(Q.get("a")).then(x=>pick(x[0])); if(Q.get("m"))rada.then(()=>{if(RADA&&NR().includes(+Q.get("r")))ro=+Q.get("r");setMode(Q.get("m"));}); });
});
