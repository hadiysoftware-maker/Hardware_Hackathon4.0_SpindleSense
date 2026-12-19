import * as T from './vendor/three.module.min.js';
import {OrbitControls} from './vendor/OrbitControls.js';
import {RoomEnvironment} from './vendor/RoomEnvironment.js';
import {build,type Part,type RigMesh} from './model';

export async function initMachine(){
const el=(id:string)=>document.getElementById(id)!;
const canvas=el('assembly') as HTMLCanvasElement,panel=el('viewport'),pin=el('pin'),menu=el('parts') as HTMLSelectElement;
const scene=new T.Scene(),rig=build(scene);
const renderer=new T.WebGLRenderer({canvas,alpha:true,antialias:true});
renderer.setPixelRatio(Math.min(devicePixelRatio,2));
renderer.toneMapping=T.ACESFilmicToneMapping;
renderer.toneMappingExposure=.94;
const camera=new T.OrthographicCamera(-10,10,10,-10,.05,130);
const pmrem=new T.PMREMGenerator(renderer),room=new RoomEnvironment();
scene.environment=pmrem.fromScene(room,.035).texture;
scene.environmentIntensity=.72;
room.dispose();pmrem.dispose();
const model=await rig,{parts,wheel}=model;
const bounds=new T.Box3().setFromObject(scene),center=bounds.getCenter(new T.Vector3());
const key=new T.DirectionalLight(0xfff6e9,2.25);
key.target.position.copy(center);
key.position.copy(center).add(new T.Vector3(-5,14,7));
const rim=new T.DirectionalLight(0xd9eaff,2.1);
rim.position.set(4,5,-7);
scene.add(key,key.target,rim,new T.HemisphereLight(0xf8fbff,0x686056,.76));
renderer.shadowMap.enabled=true;
renderer.shadowMap.type=T.PCFSoftShadowMap;
renderer.shadowMap.autoUpdate=false;
key.castShadow=true;
Object.assign(key.shadow.camera,{left:-8,right:8,top:9,bottom:-9,near:1,far:32});
key.shadow.camera.updateProjectionMatrix();
key.shadow.mapSize.set(1536,1536);
key.shadow.normalBias=.012;
key.shadow.bias=-.00018;
key.shadow.intensity=.78;
// Soft contact falloff stays under the feet even when orbiting. Only the
// assembly receives directional shadows, so no long silhouette on the backdrop.
const pad=document.createElement('canvas');
pad.width=pad.height=512;
const ctx=pad.getContext('2d')!;
const base=new T.Box3().setFromObject(parts['Base plate']);
const origin=base.getCenter(new T.Vector3());
function footprint(box:T.Box3,blur:number,alpha:number){
 ctx.filter='blur('+blur+'px)';
 ctx.fillStyle='rgba(0,0,0,'+alpha+')';
 ctx.fillRect(256+(box.min.x-origin.x)*40,256+(box.min.z-origin.z)*40,
  (box.max.x-box.min.x)*40,(box.max.z-box.min.z)*40);
}
footprint(base,32,.21);footprint(base,12,.15);
for(const foot of parts['Isolation feet'].children)if(foot.name.startsWith('RUBBER')){
 const box=new T.Box3().setFromObject(foot);
 footprint(box,5,.7);
}
const contact=new T.Mesh(new T.PlaneGeometry(12.8,12.8),
 new T.MeshBasicMaterial({map:new T.CanvasTexture(pad),transparent:true,depthWrite:false,toneMapped:false}));
contact.rotation.x=-Math.PI/2;
contact.position.set(origin.x,bounds.min.y-.005,origin.z);
contact.renderOrder=-1;
scene.add(contact);
let aspect=1;

let xray=false,autoGhost=false;
const directions:Record<string,[number,number,number]>={front:[.54,.33,1],rear:[-.65,.43,-1],side:[1,0,0],top:[0,1,.00001]};
const controls=new OrbitControls(camera,canvas);
controls.minZoom=.3;controls.maxZoom=85;controls.zoomSpeed=1.2;
controls.enablePan=false;
let dirty=true,focus='',issue='',active:string[]=[],primary='',paused=matchMedia('(prefers-reduced-motion: reduce)').matches;
let rpm=0,phase=0,previous=0,stale=true,run=false,lastMode='',lastFrame=0;
controls.addEventListener('change',()=>dirty=true);

Object.keys(parts).forEach(name=>menu.add(new Option(name,name)));
const pair='Both 685ZZ bearings';
menu.add(new Option(pair,pair));
const bearingGroups=[parts['Upper 685ZZ'],parts['Lower 685ZZ']];
const reducedMotion=matchMedia('(prefers-reduced-motion: reduce)');
let preset='front',flight:{from:ReturnType<typeof pose>;to:ReturnType<typeof pose>;start:number}|null=null,autoFocused=false;
function pose(){
 return {target:controls.target.clone(),rotation:camera.quaternion.clone(),zoom:camera.zoom};
}
function glide(now:number){
 const {from,to,start}=flight!;
 const t=T.MathUtils.clamp((now-start)/720,0,1);
 const k=t*t*(3-2*t);
 camera.zoom=from.zoom*Math.pow(to.zoom/from.zoom,k);
 // Interpolate in screen space so the part stays in view during a large zoom.
 const pan=from.zoom===to.zoom?k:(1-from.zoom/camera.zoom)/(1-from.zoom/to.zoom);
 controls.target.lerpVectors(from.target,to.target,pan);
 camera.quaternion.slerpQuaternions(from.rotation,to.rotation,k);
 camera.position.set(0,0,55).applyQuaternion(camera.quaternion).add(controls.target);
 camera.updateProjectionMatrix();
 if(t===1){flight=null;controls.update()}
 dirty=true;
}
function markView(direction:string){
 for(const button of document.querySelectorAll<HTMLElement>('[data-view]'))button.setAttribute('aria-pressed',String(direction===button.dataset.view));
}
function takeControl(){markView('');flight=null;autoFocused=false;dirty=true}
controls.addEventListener('start',takeControl);
function view(name='',direction=preset,animate=false){
 const from=pose();
 flight=null;
 focus=name;menu.value=name;window.syncMenus?.();preset=direction;
 const targets=name===pair?bearingGroups:parts[name]?[parts[name]]:Object.values(parts);
 markView(name?'':preset);
 const dir=new T.Vector3(...(name==="Accelerometer"?[-.55,.72,1]:name?[.37,.27,1]:directions[preset])).normalize();
 scene.updateMatrixWorld(true);
 const box=new T.Box3();
 for(const target of targets)box.expandByObject(target);
 const center=box.getCenter(new T.Vector3());
 camera.position.copy(center).addScaledVector(dir,55);
 controls.target.copy(center);camera.zoom=1;controls.update();camera.updateMatrixWorld();
 const bounds=new T.Box3(),p=new T.Vector3();
 for(const target of targets)target.traverse(mesh=>{
  if(!(mesh instanceof T.Mesh))return;
  const a=mesh.geometry.attributes.position;
  for(let i=0;i<a.count;i++)bounds.expandByPoint(p.fromBufferAttribute(a,i).applyMatrix4(mesh.matrixWorld).applyMatrix4(camera.matrixWorldInverse));
 });
 const size=bounds.getSize(p).clone();
 const offset=bounds.getCenter(p);offset.z=0;offset.applyQuaternion(camera.quaternion);
 camera.position.add(offset);controls.target.add(offset);
 const fill=name ? .64 : .86;
 camera.zoom=Math.min(50,fill*Math.min(20*aspect/size.x,20/size.y));
 camera.updateProjectionMatrix();controls.update();dirty=true;
 if(animate&&!reducedMotion.matches){
  flight={from,to:pose(),start:performance.now()};
  glide(flight.start);
 }
 autoGhost=!!name&&/685ZZ|Spindle cartridge|Steel shaft|Leaf striker|Accelerometer|RPM sensor/.test(name);
 shade();
}
let width=0,height=0;
function resize(){
 const w=panel.clientWidth,h=panel.clientHeight;
 if(!w||!h||(width===w&&height===h))return;
 const initial=!width,oldAspect=aspect;
 width=w;height=h;
 aspect=w/h;camera.left=-10*aspect;camera.right=-camera.left;
 camera.updateProjectionMatrix();renderer.setSize(w,h,false);
 if(initial)view(focus,preset);
 else {
  if(!flight)camera.zoom=T.MathUtils.clamp(camera.zoom*Math.min(1,aspect)/Math.min(1,oldAspect),.3,85);
  camera.updateProjectionMatrix();dirty=true;
 }
}
document.querySelectorAll<HTMLElement>('[data-view]').forEach(b=>b.onclick=()=>{takeControl();view('',b.dataset.view)});
el('ghost').onclick=()=>{xray=!(xray||autoGhost);autoGhost=false;shade()};

el('home').onclick=()=>{takeControl();xray=false;view('','front')};
menu.onchange=()=>{takeControl();view(menu.value)};
el('focusPart').onclick=()=>{autoFocused=true;view(primary,preset,true)};
for(const [id,factor] of [['closer',.76],['farther',1.32]] as const)el(id).onclick=()=>{
 takeControl();
 camera.zoom=T.MathUtils.clamp(camera.zoom/factor,.3,85);camera.updateProjectionMatrix();dirty=true;
};
function toggle(){
 const big=panel.closest('.machine')!.classList.toggle('big');
 const expand=el('expand');
 expand.title=big?'Collapse':'Expand';
 expand.setAttribute('aria-label',expand.title);expand.setAttribute('aria-pressed',String(big));
 requestAnimationFrame(resize);
}
el('expand').onclick=toggle;
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!e.defaultPrevented&&document.querySelector('.machine.big'))toggle()});
function pauseLabel(){el('freeze').textContent=paused?'Resume':'Pause'}
el('freeze').onclick=()=>{paused=!paused;dirty=true;pauseLabel()};pauseLabel();
const ray=new T.Raycaster();let down:number[];
canvas.addEventListener('pointerdown',e=>down=[e.clientX,e.clientY]);
canvas.addEventListener('pointerup',e=>{
 if(!down||Math.hypot(e.clientX-down[0],e.clientY-down[1])>4)return;
 const r=canvas.getBoundingClientRect();
 ray.setFromCamera(new T.Vector2(2*(e.clientX-r.left)/r.width-1,1-2*(e.clientY-r.top)/r.height),camera);
 const hits=ray.intersectObjects(Object.values(parts),true).filter((h):h is T.Intersection<RigMesh>=>h.object instanceof T.Mesh);
 const hit=hits.find(h=>h.object.material.opacity>.3)||hits[0];if(hit){takeControl();view(hit.object.parent!.name)}
});
const faults:Record<string,string[]>={
 'Accelerometer fault':['Accelerometer'],
 'Tachometer fault':['RPM sensor'],
 'Possible imbalance':['Spindle cartridge','Steel shaft'],
 'Inspect load and mounting':['Spindle cartridge','Bearing bolts'],
 'Possible looseness':['Bearing bolts','Coupling'],
 'Inspect bearings':['Upper 685ZZ','Lower 685ZZ']
};
let detail='';
const marker=el('faultMarker'),tag=el('faultTag'),leader=el('leader');
const dots=[el('targetA'),el('targetB')];
const alarm=new T.Color(0xff1515);
let targets:Part[]=[],pulseMaterials:T.MeshStandardMaterial[]=[],pulseStart=0;
function pulse(now:number){
 if(!pulseMaterials.length)return;
 const steady=paused||reducedMotion.matches;
 // One slow blink per second. Hold a steady highlight for reduced motion.
 const strength=steady?1:T.MathUtils.smoothstep(Math.cos((now-pulseStart)*.002*Math.PI),-.65,.65);
 for(const m of pulseMaterials){
  m.color.setHex(0x970000).lerp(alarm,strength);
  m.metalness=0;
  m.emissive.setHex(0xff0000);
  m.emissiveIntensity=.28+.8*strength;
 }
 dirty=true;
}
function faultLabel(){
 const w=panel.clientWidth,h=panel.clientHeight;
 const points:{x:number;y:number}[]=[];
 for(const g of targets){
  // Cartridge pivots are on the lower face. Point to the centre of the disc.
  const p=g.position.clone();
  if(g===wheel)p.y+=.21;
  p.project(camera);
  if(Math.abs(p.x)<=1&&Math.abs(p.y)<=1&&Math.abs(p.z)<=1){
   points.push({x:(1+p.x)*w/2,y:(1-p.y)*h/2});
  }
 }
 marker.hidden=!points.length||stale||!!flight;
 if(marker.hidden)return;
 const tw=tag.offsetWidth,th=tag.offsetHeight;
 const x=(points[0].x+points.at(-1)!.x)/2,y=(points[0].y+points.at(-1)!.y)/2;
 const between=points.length===2&&Math.abs(points[0].y-points[1].y)>th+65;
 const gap=between?Math.min(95,w*.15):40;
 const tx=T.MathUtils.clamp(x+(x>=w*.45?-tw-gap:gap),10,w-tw-10);
 const rise=focus?Math.min(h*.34,w*.33):48;
 const top=between?y-th/2:y>rise+th+12?y-rise-th:y+rise;
 const ty=T.MathUtils.clamp(top,10,h-th-40);
 const sx=T.MathUtils.clamp(x,tx+12,tx+tw-12);
 tag.style.transform='translate('+Math.round(tx)+'px,'+Math.round(ty)+'px)';
 let path='';
 dots.forEach((dot,i)=>{
  const p=points[i];
  dot.style.display=p?'':'none';
  if(!p)return;
  dot.setAttribute('cx',String(p.x));dot.setAttribute('cy',String(p.y));
  const sy=ty+(p.y>ty+th/2?th:0);
  path+='M'+sx+' '+sy+' L'+p.x+' '+p.y;
 });
 leader.setAttribute('d',path);
}
function shade(){
 renderer.shadowMap.needsUpdate=true;
 const ghost=xray||autoGhost;
 el('ghost').setAttribute('aria-pressed',String(ghost));
 for(const [name,g] of Object.entries(parts)){
  const selected=active.includes(name);
  g.children.forEach(o=>{
   const m=(o as RigMesh).material,info=m.userData;
   const fade=!selected&&name!==focus&&((ghost&&(info.glass||name==='Bearing housing'))||
      (name==='Bearing housing'&&issue==='Inspect bearings'));
   const opacity=fade?.085:info.opacity;
   m.color.copy(info.original);
   info.baseMetalness??=m.metalness;
   m.metalness=info.baseMetalness;
   m.emissiveIntensity=0;
   if(selected&&!targets.includes(g))m.color.lerp(new T.Color(0x111111),.75);
   if(m.transparent!==(opacity<1)){m.transparent=opacity<1;m.needsUpdate=true}
   o.castShadow=!fade;m.opacity=opacity;m.depthWrite=!m.transparent;
   for(const edge of o.children)(edge as T.LineSegments<T.BufferGeometry,T.LineBasicMaterial>).material.opacity=fade?.045:.12;
  });
 }
 dirty=true;
}
function highlight(){
 const prior=primary;
 const fault=!stale?faults[issue]:null;
 active=fault||[];primary=active[0]||'';
 if(issue==='Inspect bearings'&&!stale)primary=pair;
 el('mounted').textContent=stale?'Waiting for hardware':'ESP32-S3';
 targets=active.map(name=>parts[name]).filter(Boolean);
 canvas.classList.toggle('fault-active',targets.length>0);
 pulseMaterials=targets.flatMap(g=>g.children.map(o=>(o as RigMesh).material));
 if(primary!==prior)pulseStart=performance.now();
 el('faultName').textContent=primary?issue:'';
 el('faultLocation').textContent=primary===pair?'Upper and lower 685ZZ':active.join(' + ');
 marker.hidden=true;
 shade();
 el('affected').textContent=issue;
 
 el('explain').textContent=stale?'Waiting for live readings':issue?detail:'Drag to rotate · Scroll to zoom · Select a component to inspect';
 el('focusPart').hidden=!primary;
 if(primary&&primary!==prior){
  autoFocused=true;
  view(primary,preset,true);
 }else if(!primary&&autoFocused){
  autoFocused=false;
  view('',preset,!stale);
 }else if(focus&&menu.value!==focus){
  menu.value=focus;
 }
 window.syncMenus?.();
 canvas.style.opacity=stale?'.8':'1';dirty=true;
}
function drawAxes(){
 const c=(el('axes') as HTMLCanvasElement).getContext('2d')!,inv=camera.quaternion.clone().invert();
 c.clearRect(0,0,160,160);c.lineWidth=2;c.font='600 19px Montserrat';c.textAlign='center';
 for(const [label,x,y,z] of [['X',1,0,0],['Y',0,0,-1],['Z',0,1,0]] as const){
  const v=new T.Vector3(x,y,z).applyQuaternion(inv);
  if(Math.hypot(v.x,v.y)<.2)continue;
  c.beginPath();c.moveTo(80,80);c.lineTo(80+46*v.x,80-46*v.y);c.stroke();
  c.fillText(label,80+64*v.x,86-64*v.y);
 }
}
function anchor(){
 drawAxes();
 faultLabel();
 const name=focus===primary||targets.includes(parts[focus])?'':focus;
 pin.hidden=!name||stale||!!flight;
 if(pin.hidden)return;
 const p=name===pair?bearingGroups[0].position.clone().lerp(bearingGroups[1].position,.5):parts[name].position.clone();
 p.project(camera);
 pin.hidden=Math.abs(p.x)>.99||Math.abs(p.y)>.99||p.z>1;
 pin.textContent=name;
 pin.classList.toggle('closeup',!!focus);
 if(focus){
  pin.style.left='12px';pin.style.top='12px';
  return;
 }
 pin.style.left=Math.max(75,Math.min(panel.clientWidth-75,(p.x+1)*panel.clientWidth/2))+'px';
 pin.style.top=Math.max(37,(1-p.y)*panel.clientHeight/2-30)+'px';
}
function orbit(wave:number[][]|null){
 const plot=el('orbit') as HTMLCanvasElement,bounds=plot.getBoundingClientRect?.();
 if(bounds&&(bounds.bottom<0||bounds.top>innerHeight))return;
 const c=plot.getContext('2d')!;
 if(plot.width!==300||plot.height!==300)plot.width=plot.height=300;
 c.setTransform(150,0,0,150,150,150);c.clearRect(-1,-1,2,2);
 c.lineWidth=.01;c.strokeStyle='#d6d6d6';
 for(const r of [.23,.46,.69,.92]){c.beginPath();c.arc(0,0,r,0,Math.PI*2);c.stroke()}
 c.beginPath();c.moveTo(-1,0);c.lineTo(1,0);c.moveTo(0,-1);c.lineTo(0,1);c.stroke();
 c.fillStyle='#555';c.font='.135px Montserrat';c.fillText('X',.87,-.06);c.fillText('Y',.06,-.86);
 if(!wave)return;
 c.strokeStyle='#111';c.lineWidth=.022;c.beginPath();
 wave[0].forEach((x,i)=>c.lineTo(x*1.84,-wave[1][i]*1.84));c.stroke();
}
let lastCount:number|undefined,flashUntil=0,lit=false,tapeActive=false;
window.spindle={update(f,wave,lost,state,note,alarmInfo){
 stale=lost;run=!!f.motor_running;
 tapeActive=!lost&&f.tape_active===true;
 if(!lost&&run&&f.rpm_valid&&lastCount!=null&&f.tach_pulses!>lastCount)flashUntil=performance.now()+90;
 lastCount=lost?undefined:f.tach_pulses;
 if(lost||!run)flashUntil=0;
 rpm=stale||!f.rpm_valid?0:f.rpm??0;
 const valid=!lost&&f.accel_valid&&wave?.length===3;
 detail=lost?'':note||'';
 issue='';
 if(!lost){
  if(!f.accel_valid)issue='Accelerometer fault';
  else if(!f.rpm_valid&&state!=='SETTLING')issue='Tachometer fault';
  else if(!f.current_valid)issue='Current input invalid';
  else if(alarmInfo){
   issue=alarmInfo.label;
   detail=alarmInfo.reason+' '+alarmInfo.action;
  }
  else if(['CHECK','STOP'].includes(state)){
   if(detail.includes('imbalance'))issue='Possible imbalance';
   else if(detail.includes('looseness'))issue='Possible looseness';
   else if(detail.includes('bearings'))issue='Inspect bearings';
   else issue='Vibration alert';
  }
 }
 const mode=JSON.stringify([stale,run,issue,detail]);
 if(lastMode!==mode){lastMode=mode;highlight()}
 el('source').textContent='Hardware';
 el('motion').textContent=stale||!f.rpm_valid?'No speed data':(rpm?(run?'Running':'Coasting'):'Stopped')+' · '+Math.round(rpm)+' rpm';
 el('order').textContent=stale||!f.rpm_valid?'—':'1× '+(rpm/60).toFixed(1)+' Hz';
 el('scale').textContent='±0.5 g';orbit(valid?wave:null);
}};
function frame(now:number){
 requestAnimationFrame(frame);
 const glow=!stale&&issue!=='Tachometer fault'&&(tapeActive||now<flashUntil);
 if(lit!==glow){
  lit=glow;dirty=true;canvas.classList.toggle('tape-lit',lit);
  model.lamp.emissive.setHex(0x00ff42);
  model.lamp.emissiveIntensity=lit?3:0;
 }
 const rotating=!paused&&rpm>0&&!stale;
 const blinking=pulseMaterials.length&&!paused&&!reducedMotion.matches;
 if(!dirty&&!flight&&!rotating&&!blinking)return;
 if(now-lastFrame<25&&!dirty)return;
 lastFrame=now;
 if(flight)glide(now);
 pulse(now);
 const dt=Math.min(.1,(now-previous)/1000);previous=now;
 if(!rotating&&tapeActive&&!rpm&&!paused&&phase!==Math.PI/2){
  phase=Math.PI/2;dirty=true;
 }
 if(rotating){
  phase=(phase+rpm*dt*Math.PI/900)%(2*Math.PI);
  model.spin(phase);
  dirty=true;
 }else if(stale||!rpm){
  model.spin(phase);
 }
 if(dirty){renderer.render(scene,camera);if(!canvas.hasAttribute("data-painted"))canvas.setAttribute("data-painted","");anchor();dirty=false}
}
requestAnimationFrame(frame);


resize();
// Persist view geometry only. Never restore a motor state, fault or measurement.
const viewKey='spindle.camera.v1';
try{
 const saved=JSON.parse(sessionStorage.getItem(viewKey)??'null');
 if(saved && performance.getEntriesByType('navigation').some(e=>(e as PerformanceNavigationTiming).type==='reload') &&
    Array.isArray(saved.pose)&&saved.pose.length===7&&saved.pose.every(Number.isFinite)){
  camera.position.fromArray(saved.pose); controls.target.fromArray(saved.pose,3);
  camera.zoom=T.MathUtils.clamp(saved.pose[6],.3,85);
  camera.updateProjectionMatrix();controls.update();markView('');
 }
}catch{/* Private browsing may prevent storage. */}
addEventListener('pagehide',()=>{
 try{
  if(autoFocused||flight)sessionStorage.removeItem(viewKey);
  else sessionStorage.setItem(viewKey,JSON.stringify({pose:[...camera.position.toArray(),...controls.target.toArray(),camera.zoom]}));
 }catch{/* No persistent storage. */}
});
new ResizeObserver(resize).observe(panel);
dispatchEvent(new Event('model-ready'));
}
