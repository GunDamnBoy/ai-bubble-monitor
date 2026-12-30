/* 首屏：一顆泡泡。只讀 data.json 來畫，不計分、不改任何數字。
   膜的厚薄＝綜合溫度；裡面的球＝觸發器，離膜愈近代表離門檻愈近，亮的貼在膜上；一串小球＝每天的綜合溫度。 */
"use strict";
/* 貼圖直接用數字算，不經過 canvas：iPhone 的 Safari 會在 canvas 讀出時加雜訊，漸層會出現黑斑 */
const TexGrad=(T,stops,h=512)=>{const d=new Uint8Array(h*4*4),hx=c=>[1,3,5].map(i=>parseInt(c.slice(i,i+2),16)),S=stops.map(s=>[s[0],hx(s[1])]);for(let y=0;y<h;y++){const t=1-(y+.5)/h;let i=0;while(i<S.length-2&&t>S[i+1][0])i++;const a=S[i],b=S[i+1],u=Math.min(1,Math.max(0,(t-a[0])/(b[0]-a[0])));for(let x=0;x<4;x++){const o=(y*4+x)*4;for(let k=0;k<3;k++)d[o+k]=Math.round(a[1][k]+(b[1][k]-a[1][k])*u);d[o+3]=255}}const t=new T.DataTexture(d,4,h,T.RGBAFormat);t.magFilter=t.minFilter=T.LinearFilter;t.needsUpdate=true;return t};
const TexGlow=(T,stops,n=128)=>{const d=new Uint8Array(n*n*4);for(let y=0;y<n;y++)for(let x=0;x<n;x++){const r=Math.min(1,Math.hypot(x+.5-n/2,y+.5-n/2)/(n/2)),o=(y*n+x)*4;let i=0;while(i<stops.length-2&&r>stops[i+1][0])i++;const a=stops[i],b=stops[i+1],u=Math.min(1,Math.max(0,(r-a[0])/(b[0]-a[0])));d[o]=d[o+1]=d[o+2]=255;d[o+3]=Math.round(255*(a[1]+(b[1]-a[1])*u))}const t=new T.DataTexture(d,n,n,T.RGBAFormat);t.magFilter=t.minFilter=T.LinearFilter;t.needsUpdate=true;return t};
/* 手機頁籤列：電腦版右上角的連結，在手機上變成站名下方一排可左右滑的頁籤。首屏往下捲時貼在頂端並標出現在位置；離開首屏後往上滑才出現 */
function MTabs(nav,stage,o={}){
const src=nav?[...nav.querySelectorAll('a')]:[];if(!src.length||!stage||document.querySelector('.mtabs'))return;
const st=document.createElement('style');st.textContent=`.mtabs{display:none}@media(max-width:${o.max||899}px){.mtabs{display:block;position:sticky;top:-56px;height:102px;margin-bottom:-102px;z-index:${o.z||25};pointer-events:none;transition:transform .28s,visibility .28s}.mtabs.off{transform:translateY(-104px);visibility:hidden}.reading .mtabs{display:none}.mtabs>div{position:absolute;inset:56px 0 0;pointer-events:auto;transition:background .25s}.mtabs.st>div{background:rgba(${o.k||'var(--k)'},.93)}.mtabs ul{display:flex;gap:0 22px;list-style:none;margin:0;padding:0 18px;overflow-x:auto;overscroll-behavior-x:contain;scrollbar-width:none;-webkit-mask-image:linear-gradient(90deg,#000 calc(100% - 44px),transparent);mask-image:linear-gradient(90deg,#000 calc(100% - 44px),transparent)}.mtabs.end ul{-webkit-mask-image:none;mask-image:none}.mtabs ul::-webkit-scrollbar{display:none}.mtabs li{flex:none;margin:0;padding:0}.mtabs a{display:flex;align-items:center;height:46px;font:500 15px/1 "Noto Sans TC","PingFang TC",sans-serif;letter-spacing:0;color:inherit;text-decoration:none;white-space:nowrap;box-shadow:none}.mtabs a[aria-current]{font-weight:700;box-shadow:inset 0 -2.5px currentColor}.mtabs a:focus-visible{outline:3px solid currentColor;outline-offset:-4px}}@media(max-width:${o.max||899}px) and (prefers-reduced-motion:reduce){.mtabs{transition:none}}`;document.head.append(st);
const bar=document.createElement('nav');bar.className='mtabs';bar.setAttribute('aria-label','頁籤');bar.innerHTML='<div><ul></ul></div>';const ul=bar.querySelector('ul'),L=src.map(a=>{const c=document.createElement('a');c.href=a.getAttribute('href');c.textContent=a.textContent;const li=document.createElement('li');li.append(c);ul.append(li);const h=c.getAttribute('href');return{c,id:h[0]==='#'?h.slice(1):''}});
bar.style.color=getComputedStyle(stage).color;stage.before(bar);
const calm=matchMedia('(prefers-reduced-motion:reduce)').matches;let on=null,py=scrollY,tk=0;
ul.addEventListener('click',e=>{const l=L.find(x=>x.c===e.target.closest('a')),t=l&&l.id&&document.getElementById(l.id);if(t){e.preventDefault();t.scrollIntoView({behavior:calm?'auto':'smooth'})}});
const end=()=>bar.classList.toggle('end',ul.scrollLeft+ul.clientWidth>=ul.scrollWidth-6);ul.addEventListener('scroll',end,{passive:true});
function upd(){tk=0;const y=scrollY,top=stage.getBoundingClientRect(),past=top.bottom<120;bar.classList.toggle('st',top.top<-48);
if(!past)bar.classList.remove('off');else if(o.own)bar.classList.add('off');else if(y>py+6)bar.classList.add('off');else if(y<py-10)bar.classList.remove('off');if(Math.abs(y-py)>6)py=y;
let c=null,m=-1e9;for(const l of L){const t=l.id&&document.getElementById(l.id);if(!t||!t.offsetParent&&!t.offsetHeight)continue;const r=t.getBoundingClientRect().top;if(r<innerHeight*.45&&r>m){m=r;c=l}}
if(c!==on){on&&on.c.removeAttribute('aria-current');on=c;if(c){c.c.setAttribute('aria-current','true');const li=c.c.parentNode;ul.scrollTo({left:li.offsetLeft-(ul.clientWidth-li.offsetWidth)/2,behavior:calm?'auto':'smooth'})}else ul.scrollTo({left:0,behavior:calm?'auto':'smooth'})}}
addEventListener('scroll',()=>{tk=tk||requestAnimationFrame(upd)},{passive:true});addEventListener('resize',()=>{end();upd()});end();upd()}
{
const $b=i=>document.getElementById(i),root=document.documentElement,calm=matchMedia('(prefers-reduced-motion:reduce)').matches,esc=s=>String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const SHORT={hy80:'高收益債利差',ccc12:'CCC 級利差',gsy150:'半導體兩年漲幅',cpi4:'美國 CPI',policy_gap:'政策利率與名目成長',y10_5:'美債 10 年',megaipo:'巨型 AI 公司上市',sahm05:'失業率轉折'};
const get=async()=>{try{const r=await fetch('data.json',{cache:'no-store'});if(r.ok)return await r.json()}catch(e){}return JSON.parse($b('dashboard-data').textContent)};
const cn=n=>n<=10?'零一二三四五六七八九十'[n]:String(n),md=s=>`${+s.slice(5,7)} 月 ${+s.slice(8)} 日`,f1=v=>v==null?'—':Number(v).toFixed(1);
let ob=null,k0='hero';const st=[...document.querySelectorAll('.bstep')],view=$b('bview');
get().then(D=>{
 const T=D.triggers||[],on=T.filter(t=>Number(t.state)>=1),q=((D.quadrant||{}).regime||'').split('（'),z=(D.zones||[]).find(a=>D.composite<=a.max)||(D.zones||[]).slice(-1)[0]||{},H=(D.history||[]).filter(h=>h.composite!=null&&h.dims&&h.dims.L1!=null);
 const h=q[0]||z.label||'綜合溫度',i=h.indexOf('但');$b('bh1').innerHTML=i>0?`<span>${esc(h.slice(0,i))}，</span><span>${esc(h.slice(i))}。</span>`:`<span>${esc(h)}。</span>`;
 const p=H.length>1?H[H.length-2].composite:null;$b('blead').textContent=`綜合溫度 ${f1(D.composite)}，屬於「${z.label||'—'}」。${on.length?`${cn(T.length)}個觸發器亮了${cn(on.length)==='二'?'兩':cn(on.length)}個：${on.map(t=>SHORT[t.id]||t.name).join('、')}。`:`${cn(T.length)}個觸發器都沒有亮。`}`;
 $b('bdate').textContent=`更新 ${(D.meta||{}).built||'—'}${p==null?'':p===D.composite?'，和前一次相同':`，前一次 ${f1(p)}`}`;$b('bnum').textContent=f1(D.composite);
 $b('bth').innerHTML=`${cn(T.length)}個觸發器，<br>${on.length?`亮了${on.length===2?'兩':cn(on.length)}個。`:'都沒有亮。'}`;
 $b('btl').innerHTML=[...T].sort((a,b)=>b.state-a.state||(b.prog||0)-(a.prog||0)).map(t=>`<li class="${t.state>=1?'on':''}"><i></i><span>${esc(SHORT[t.id]||t.name)}</span><b>${esc(t.value)}</b></li>`).join('');
 const dm=D.dimMeta||{},ks=Object.keys(D.dims||{}),hi=ks.slice().sort((a,b)=>D.dims[b]-D.dims[a])[0];$b('blh').innerHTML=hi?`最燙的一層，<br>是${esc(dm[hi]?dm[hi].name:hi)}。`:'三層膜。';
 $b('bll').innerHTML=ks.map(k=>`<li><b>${f1(D.dims[k])}</b><span>${esc((dm[k]||{}).name||k)}</span><small>占 ${Math.round(((dm[k]||{}).w||0)*100)}%</small></li>`).join('');
 if(H.length>5){const a=H[0],mx=H.reduce((x,y)=>y.composite>x.composite?y:x),mn=H.reduce((x,y)=>y.composite<x.composite?y:x),d=D.composite-a.composite;$b('bhh').innerHTML=`${md(a.date)}以來，<br>${Math.abs(d)<2?'溫度差不多。':d>0?`升了 ${f1(d)} 度。`:`降了 ${f1(-d)} 度。`}`;$b('bhl').innerHTML=[[a.composite,'起點',a.date],[mx.composite,'最高',mx.date],[mn.composite,'最低',mn.date]].map(x=>`<li><b>${f1(x[0])}</b><span>${x[1]}</span><small>${md(x[2])}</small></li>`).join('')}
 try{if(!window.THREE)throw 0;ob=Bubble($b('bgl'),view,{c:D.composite,T,dims:ks.map(k=>D.dims[k]),names:ks.map(k=>(dm[k]||{}).name||k),H})}catch(e){root.classList.add('nogl');console.warn('沒有 3D：',e&&e.message||e)}scroll()
}).catch(e=>{$b('bh1').innerHTML='<span>資料讀取失敗，</span><span>請重新整理。</span>';root.classList.add('nogl');console.error(e)});
function scroll(){const y=scrollY,vh=view.clientHeight,c=st.map(e=>e.offsetTop+e.offsetHeight-vh);let i=0;while(i<c.length-1&&y>=c[i+1])i++;const j=Math.min(i+1,c.length-1),u=j===i?0:Math.min(1,Math.max(0,((y-c[i])/(c[j]-c[i])-.14)/.72)),k=st[u<.5?i:j].dataset.k;ob&&ob.go(st[i].dataset.k,st[j].dataset.k,u);if(k!==k0){k0=k;view.className='bview '+k+(k==='hero'?'':' on')}}
addEventListener('scroll',scroll,{passive:true});addEventListener('resize',scroll);

function Bubble(cv,view,D){
const T=THREE,P=Math.PI,rd=new T.WebGLRenderer({canvas:cv,antialias:true,powerPreference:'high-performance'}),sc=new T.Scene(),cam=new T.PerspectiveCamera(30,1,.1,200),V=new T.Vector3();
sc.background=TexGrad(T,[[0,'#2b0630'],[.45,'#7c1f55'],[.8,'#d0507c'],[1,'#e8738f']]);
const thin=Math.max(0,Math.min(1,D.c/100)),U={t:{value:0},th:{value:thin},a:{value:1},dim:{value:0},hl:{value:1}};
const VS='uniform float t;varying vec3 n,p,w;void main(){vec3 q=position;float k=.035;q+=normal*k*(sin(q.y*1.7+t*.9)+sin(q.x*2.1-t*.7)+sin(q.z*1.9+t*.6))*.5;n=normalize(normalMatrix*normal);w=position;vec4 v=modelViewMatrix*vec4(q,1.);p=v.xyz;gl_Position=projectionMatrix*v;}';
const FS=`uniform float t,th,a,dim,hl;varying vec3 n,p,w;
float h(vec3 a){return fract(sin(dot(a,vec3(12.9,78.2,37.7)))*43758.5);}
float ns(vec3 x){vec3 i=floor(x),f=fract(x);f=f*f*(3.-2.*f);return mix(mix(mix(h(i),h(i+vec3(1,0,0)),f.x),mix(h(i+vec3(0,1,0)),h(i+vec3(1,1,0)),f.x),f.y),mix(mix(h(i+vec3(0,0,1)),h(i+vec3(1,0,1)),f.x),mix(h(i+vec3(0,1,1)),h(i+vec3(1,1,1)),f.x),f.y),f.z);}
float fb(vec3 x){return ns(x)*.5+ns(x*2.1)*.27+ns(x*4.3)*.14+ns(x*8.7)*.07;}
void main(){vec3 v=normalize(-p),N=normalize(n);float c=abs(dot(N,v)),F=pow(1.-c,2.2);vec3 q=w*.62;float s=t*.05;q.x+=1.6*fb(q*1.1+vec3(3.,s,0.));q.y+=1.2*fb(q*1.3+vec3(7.,-s*1.4,s));
 float d=mix(560.,120.,th)+210.*(1.-(w.y+3.2)/6.4)+330.*fb(q*1.15);float o=2.*1.33*d*sqrt(1.-(1.-c*c)/1.77);vec3 col=.5-.5*cos(6.28318*o/vec3(630.,532.,455.));col=mix(vec3(dot(col,vec3(.33))),col,.92);col=mix(col,vec3(1.,.80,.88),.24);
 vec3 r=reflect(-v,N);r=normalize(r);vec3 L1=normalize(vec3(-.70,.62,.22)),L2=normalize(vec3(.72,-.60,.16));float s1=smoothstep(.945,.992,dot(r,L1))*hl,s2=smoothstep(.975,.995,dot(r,L2))*hl;
 float al=.05+.88*F+.10*col.r;vec3 k=col*(.72+.55*F);float s0=max(s1,s2*.7);k=mix(k,vec3(1.,.97,.98),s0);gl_FragColor=vec4(k,clamp(max(al,s0*.92),0.,1.)*a*(1.-dim));}`;
const film=(r,u,s)=>new T.Mesh(new T.SphereGeometry(r,s||128,s?s*.7|0:96),new T.ShaderMaterial({uniforms:u,vertexShader:VS,fragmentShader:FS,transparent:true,depthWrite:false,side:T.FrontSide}));
const RB=3.05,G=new T.Group();sc.add(G);const A=film(RB,U),B=film(RB,U);B.material.uniforms={...U,hl:{value:0}};B.material.side=T.BackSide;B.renderOrder=-1;G.add(B,A);G.rotation.z=.25;
/* 三層膜 */
const L=D.dims.map((v,i)=>{const u={t:U.t,th:{value:(v||0)/100},a:{value:0},dim:{value:0},hl:{value:.55}},m=film([2.62,1.86,1.14][i]||1,u,80);m.renderOrder=-2-i;G.add(m);return{u,m,r:[2.62,1.86,1.14][i]||1}});
/* 光暈貼圖與觸發器 */
const gt=TexGlow(T,[[0,1],[.18,.5],[.45,.12],[1,0]]);
const O=D.T.map((t,i)=>{const lit=t.state>=1,n=D.T.length,y=1-(i+.5)/n*2,r=Math.sqrt(1-y*y),a=i*2.39996+.6,p=lit?1:Math.max(0,Math.min(100,t.prog==null?0:t.prog))/100,R=lit?RB*1.01:.55+(RB-.75)*p*.92,g=new T.Group();
 g.add(new T.Mesh(new T.SphereGeometry(lit?.17:.115,32,24),new T.MeshBasicMaterial({color:lit?'#fff6d6':'#ffc2d4',transparent:lit})));const s=new T.Sprite(new T.SpriteMaterial({map:gt,color:lit?'#ffd98a':'#ff8fb5',transparent:true,depthWrite:false,blending:T.AdditiveBlending,opacity:lit?1:.45}));s.scale.setScalar(lit?2.1:.95);g.add(s);g.position.set(Math.cos(a)*r*R,y*R*.92,Math.sin(a)*r*R);g.children.forEach(c=>c.renderOrder=lit?4:-1);G.add(g);
 const e=document.createElement('span');e.className='bl'+(lit?' lit':'');e.innerHTML=`${esc(SHORT[t.id]||t.name)}<b>${esc(String(t.value).split(' vs ')[0])}</b>`;$b('blb').append(e);return{g,s,lit,e}});
const LN=D.names.map((n,i)=>{const e=document.createElement('span');e.className='bl ly';e.innerHTML=`${esc(n)}<b>${f1(D.dims[i])}</b>`;$b('blb').append(e);return e});
/* 每天一顆 */
const H=D.H,N=H.length,mn=Math.min(...H.map(h=>h.composite)),mx=Math.max(...H.map(h=>h.composite)),MD=(mn+mx)/2,HP=i=>{const u=N>1?i/(N-1):1,a=.62-(1-u)*2*P*.965;return new T.Vector3(Math.sin(a)*4.7,(H[i].composite-MD)*.2,Math.cos(a)*4.7)};
const beads=new T.InstancedMesh(new T.SphereGeometry(1,24,18),new T.MeshBasicMaterial({color:'#ffffff',transparent:true,opacity:0,depthWrite:false}),Math.max(1,N));{const m=new T.Matrix4(),c0=new T.Color('#ff9fbd'),c1=new T.Color('#fff1c4');for(let i=0;i<N;i++){const p=HP(i),s=(i===N-1?.12:0)+.045+.07*((H[i].composite-mn)/((mx-mn)||1));m.makeScale(s,s,s);m.setPosition(p);beads.setMatrixAt(i,m);beads.setColorAt&&beads.setColorAt(i,c0.clone().lerp(c1,(H[i].composite-mn)/((mx-mn)||1)))}}sc.add(beads);
const wire=new T.Line(new T.BufferGeometry().setFromPoints(H.map((_,i)=>HP(i))),new T.LineBasicMaterial({color:'#ffd5e2',transparent:true,opacity:0}));sc.add(wire);
const HN=[H.findIndex(h=>h.composite===mx),N-1].map((i,j)=>{const e=document.createElement('span');e.className='bl hi';e.innerHTML=`${j?'今天':'最高，'+md(H[i].date)}<b>${f1(H[i].composite)}</b>`;$b('blb').append(e);return[e,i]});
let W=1,HH=1,mob=false,tgt=null,cur=null,vis=true,t0=performance.now(),dirty=true,ptr=[0,0],pp=[0,0];
const PS={hero:m=>m?{p:[0,.2,18.8],s:[.5,.3],f:33,tr:.0,ly:0,hs:0,sp:.05}:{p:[0,.3,15.2],s:[.585,.46],f:30,tr:0,ly:0,hs:0,sp:.05},
 trig:m=>m?{p:[0,1,14.4],s:[.5,.275],f:33,tr:1,ly:0,hs:0,sp:.02}:{p:[0,1.2,11.8],s:[.67,.5],f:30,tr:1,ly:0,hs:0,sp:.02},
 layer:m=>m?{p:[2.2,2.4,15],s:[.5,.29],f:33,tr:0,ly:1,hs:0,sp:.05}:{p:[2.4,2.2,12.2],s:[.68,.5],f:30,tr:0,ly:1,hs:0,sp:.05},
 hist:m=>m?{p:[1.8,6.6,30],s:[.5,.3],f:34,tr:0,ly:0,hs:1,sp:.05}:{p:[2.3,6,20.6],s:[.715,.5],f:32,tr:0,ly:0,hs:1,sp:.05}};
const mix=(a,b,u)=>a+(b-a)*u;if(matchMedia('(hover:hover)').matches)addEventListener('pointermove',e=>{ptr=[e.clientX/innerWidth-.5,e.clientY/innerHeight-.5]},{passive:true});
function size(){W=view.clientWidth;HH=view.clientHeight;mob=W<900;rd.setPixelRatio(Math.min(devicePixelRatio||1,mob?1.75:1.6));rd.setSize(W,HH,false);cam.aspect=W/HH;dirty=true}
const scr=(v,r)=>{V.copy(v);if(r)V.applyMatrix4(G.matrixWorld);V.project(cam);return[(V.x+1)/2*W,(1-V.y)/2*HH]};
function frame(now){requestAnimationFrame(frame);if(!vis||!tgt)return;const dt=Math.min(.05,(now-t0)/1000);t0=now;if(calm&&!dirty)return;dirty=false;const e=calm||!cur?1:1-Math.exp(-dt*4.6);
 if(!cur)cur=JSON.parse(JSON.stringify(tgt));for(const k of['f','tr','ly','hs','sp'])cur[k]=mix(cur[k],tgt[k],e);cur.p=cur.p.map((v,i)=>mix(v,tgt.p[i],e));cur.s=cur.s.map((v,i)=>mix(v,tgt.s[i],e));pp[0]+=(ptr[0]-pp[0])*.05;pp[1]+=(ptr[1]-pp[1])*.05;
 U.t.value=calm?0:now/1000;if(!calm)G.rotation.y+=dt*cur.sp*2;U.dim.value=cur.ly*.55;U.a.value=1;L.forEach(l=>{l.u.a.value=cur.ly*(.95);l.m.visible=cur.ly>.02;l.m.scale.setScalar(.7+.3*cur.ly)});
 O.forEach((o,i)=>{const z=1+(calm?0:(o.lit?.14:.05)*Math.sin(now/700+i));o.s.scale.setScalar((o.lit?2.1:.95)*z);o.g.visible=cur.ly<.6&&cur.hs<.95;o.g.scale.setScalar(Math.max(.001,1-cur.ly))});beads.material.opacity=cur.hs;wire.material.opacity=cur.hs*.55;beads.visible=wire.visible=cur.hs>.02;
 const w=mob?1:Math.max(1,1.5/(W/HH));cam.fov=cur.f*Math.min(1.35,w);cam.position.set(cur.p[0]+(calm?0:pp[0]*1.2),cur.p[1]-(calm?0:pp[1]),cur.p[2]);V.set(0,0,0);cam.lookAt(V);cam.setViewOffset(W,HH,(.5-cur.s[0])*W,(.5-cur.s[1])*HH,W,HH);cam.updateMatrixWorld();sc.updateMatrixWorld();rd.render(sc,cam);
 if(cur.tr>.3){const done=[];O.map(o=>({o,p:scr(o.g.position,1)})).sort((a,b)=>a.p[1]-b.p[1]).forEach(({o,p})=>{const w=o.e.offsetWidth,l=p[0]+w+22>W-4;let x=l?p[0]-w-14:p[0]+14,y=p[1];x=Math.max(6,Math.min(W-w-6,x));for(const d of done)if(Math.abs(d[1]-y)<24&&x<d[0]+d[2]&&d[0]<x+w)y=d[1]+24;done.push([x,y,w]);o.e.style.transform=`translate(${x}px,${y}px) translateY(-50%)`})}
 if(cur.hs>.3)HN.forEach(([e,i])=>{const p=scr(HP(i));e.style.transform=`translate(${Math.max(6,Math.min(W-e.offsetWidth-6,p[0]-e.offsetWidth/2))}px,${p[1]-30}px) translateY(-50%)`});
 if(cur.ly>.3){const R=(G.position,L.map(l=>l.r));LN.forEach((e,i)=>{const a=[.62,.0,-.75][i],p=(V.set(Math.cos(a)*R[i],Math.sin(a)*R[i],0),scr(V.clone(),0));e.style.transform=`translate(${Math.min(W-e.offsetWidth-6,p[0]+8)}px,${p[1]}px) translateY(-50%)`})}}
new IntersectionObserver(e=>{vis=e[0].isIntersecting;t0=performance.now()}).observe(view);addEventListener('resize',size);size();requestAnimationFrame(frame);
return{go(a,b,u){a=PS[a](mob);b=PS[b](mob);u=u*u*(3-2*u);tgt={p:a.p.map((v,i)=>mix(v,b.p[i],u)),s:a.s.map((v,i)=>mix(v,b.s[i],u))};for(const k of['f','tr','ly','hs','sp'])tgt[k]=mix(a[k],b[k],u);dirty=true}}
}
}
MTabs(document.querySelector('.btop nav'),document.querySelector('.bstage'),{k:'43,6,48'});
