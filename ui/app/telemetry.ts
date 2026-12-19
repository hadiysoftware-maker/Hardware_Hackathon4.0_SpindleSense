import type {RunRequest,Packet,Reading,DriveCommand} from './types';
export function initTelemetry(){
type Controls={report:HTMLAnchorElement;sessions:HTMLSelectElement;downloadReport:HTMLAnchorElement;raw:HTMLAnchorElement;progress:HTMLProgressElement};
const $=<K extends string>(id:K)=>document.getElementById(id)! as K extends keyof Controls?Controls[K]:HTMLElement, put=(id:string,v:unknown)=>{const node=$(id);if(node.textContent!==String(v))node.textContent=String(v)};
const colors=['#111','#555','#777'];
let ws:WebSocket,d={} as Packet,last=performance.now(),revision='';
const fmt=(x:number|null|undefined,n=2)=>x==null?'—':x.toFixed(n);
function send(cmd:DriveCommand,value?:number|string|RunRequest){if(ws.readyState===1)ws.send(JSON.stringify({cmd,value}))}
window.sendDrive=(cmd,value)=>{
 if(ws.readyState!==1)return false;
 if(cmd!=='stop'&&(!d.tcp_connected||d.mode!=='tcp'||!d.f||performance.now()-last>=1000))return false;
 send(cmd,value);
 return true;
};
setInterval(()=>{
 if(d.operator && d.f?.motor_armed && performance.now()-last<900)
  send('keepalive');
},400);
let retry=250,received=0,historyKey='',socketTimer:ReturnType<typeof setTimeout>;
function connect(){
 const socket=ws=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+'/ws');
 received=performance.now();
 socket.onmessage=e=>{
  if(ws!==socket)return;
  received=performance.now();retry=250;
  d=JSON.parse(e.data);last=received-1000*d.age;
  if(d.changes)window.dispatchEvent(new Event('hardware-events'));
  render();
 };
 socket.onclose=()=>{
  if(ws!==socket)return;
  last=-Infinity;render();
  socketTimer=setTimeout(connect,retry+Math.random()*100);
  retry=Math.min(5000,retry*2);
 };
}
addEventListener('online',()=>{
 if(ws?.readyState===3){clearTimeout(socketTimer);connect()}
});
for(const id of ['save','cancel','record','finish'] as const)$(id).onclick=()=>send(id);
$('learn').onclick=()=>{if(confirm('Use the next six stable windows as a healthy reference?'))send('learn')};
$('reset').onclick=()=>{if(confirm('Delete the saved reference for '+d.key+'?'))send('reset',d.key)};

function links(){
 for(const [id,ext] of [['raw','bin'],['report','html'],['downloadReport','html?download=true']] as const){
  if($('sessions').value)$(id).href='/file/'+$('sessions').value+'.'+ext;
  else $(id).removeAttribute('href');
 }
}
$('sessions').onchange=links;
const plots=['wave','fft','speed','current','rms','audio'];
const downloads=plots.map(id=>{
 const canvas=$(id) as HTMLCanvasElement;
 const button=document.createElement('button');
 button.className='savePlot';button.textContent='Save PNG';button.disabled=true;
 const title=canvas.parentElement!.querySelector('h3')!.textContent!;
 button.setAttribute('aria-label','Save '+title+' as PNG');
 button.onclick=()=>{
  if(!window.driveFrame||window.driveFrame.stale||performance.now()-last>=1000)return;
  const stamp=new Date().toISOString();
  const image=document.createElement('canvas');
  image.width=Math.max(360,canvas.width);image.height=canvas.height+64;
  const c=image.getContext('2d')!;
  c.fillStyle='white';c.fillRect(0,0,image.width,image.height);
  c.fillStyle='#111';c.font='600 14px Montserrat, sans-serif';
  c.fillText(title+' · '+['XYZ g / 100 ms','Peak g / Hz','rpm / 30 s','A / 30 s','g / 30 s','I2S octave bands / dBFS'][plots.indexOf(id)],12,20);
  c.font='12px Montserrat, sans-serif';c.fillText(stamp,12,42);
  c.drawImage(canvas,0,56);
  const link=document.createElement('a');
  link.download=id+'-'+stamp.replace(/:/g,'-')+'.png';link.href=image.toDataURL();link.click();
 };
 canvas.after(button);
 return button;
});
function chart(id:string,series:(number|null|undefined)[][],min:number,max:number,labels:(string|number)[],orders:number[]=[]){
 const el=$(id) as HTMLCanvasElement;
 if(el.getBoundingClientRect){
  const bounds=el.getBoundingClientRect();
  if(!bounds.width||bounds.bottom<0||bounds.top>innerHeight)return;
 }
 const ctx=el.getContext('2d')!,r=Math.min(2,devicePixelRatio),w=el.clientWidth,h=el.clientHeight;
 if(el.width!==Math.round(w*r)||el.height!==Math.round(h*r)){
  el.width=Math.round(w*r);el.height=Math.round(h*r);
 }
 ctx.setTransform(r,0,0,r,0,0);ctx.clearRect(0,0,w,h);
 const left=46,W=w-left-12,H=h-40,Y=(v:number)=>16+H*(max-v)/(max-min);
 ctx.font='500 10px Montserrat, sans-serif';ctx.fillStyle='#555';ctx.textAlign='right';
 for(let i=0;i<=4;i++){
  const v=min+(max-min)*i/4,y=Y(v);
  ctx.fillText(fmt(v,max>=10||min< -1?0:2),left-8,y+4);
  ctx.strokeStyle='#ddd';ctx.beginPath();ctx.moveTo(left,y);ctx.lineTo(w-8,y);ctx.stroke();
 }
 ctx.textAlign='center';
 if(id==='audio'){
  const step=W/8;
  if(!series[0].length){
   ctx.fillStyle='#555';ctx.fillText('No audio data',left+W/2,16+H/2);
  }
  series[0].forEach((v,i)=>{
   const y=Y(Math.max(min,Math.min(max,v??min)));
   ctx.fillStyle='#111';ctx.fillRect(left+step*(i+.16),y,step*.68,16+H-y);
  });
  labels.forEach((l,i)=>ctx.fillText(String(l),left+step*(i+.5),h-4,step-1));
  return;
 }
 labels.forEach((l,i)=>ctx.fillText(String(l),left+W*(i/(labels.length-1)),h-4));
 orders.forEach((f,i)=>{
  const x=left+W*f/184;ctx.fillStyle='#111';ctx.fillText((i+1)+'x',x,11);
  ctx.strokeStyle='#888';ctx.setLineDash([4,5]);ctx.beginPath();ctx.moveTo(x,15);ctx.lineTo(x,H+16);ctx.stroke();ctx.setLineDash([]);
 });
 series.forEach((a,k)=>{
  ctx.setLineDash([[],[6,3],[2,2]][k]);ctx.strokeStyle=colors[k];ctx.lineWidth=1.6;ctx.beginPath();let gap=true;
  a.forEach((v,i)=>{
   if(v==null){gap=true;return}
   const x=left+W*i/(a.length-1),y=Y(v);
   if(gap){ctx.moveTo(x,y);gap=false}else ctx.lineTo(x,y);
  });ctx.stroke();
 });
}
let paint=0, revisionDrive='';
function render(){
 const online=ws?.readyState===1;
 const stale=!online||d.mode!=='tcp'||!d.f||performance.now()-last>=1000||!d.tcp_connected||d.device_status?.online!==true;
 const f=stale?{}:d.f;
 const state=stale?(online&&d.tcp_connected?'SYNCING':'LINK LOST'):d.state;
 const drive={starting:d.starting,boot:d.device_status?.session_id,oneClick:d.device_status?.one_click,autoStop:d.auto_stop,buzzer:!!d.device_status?.buzzer_test,stale,online,f,state,operator:d.operator,transport:d.tcp_connected,ack:online?d.ack:'',lastStop:d.last_stop};
 window.driveFrame=drive;
 // Update interlocks immediately, even when background tabs suspend painting.
 const r:Partial<Reading>=f;
 const key=JSON.stringify([drive.starting,drive.boot,drive.oneClick,drive.autoStop,drive.buzzer,stale,online,state,drive.operator,drive.transport,drive.ack,drive.lastStop?.id,
  r.motor_running,r.motor_armed,r.driver_ready,r.current_valid,r.accel_valid,r.rpm_valid,
  r.motor_running?false:r.rpm,r.target_duty,r.target_rpm,r.current_valid?null:r.current_mv]);
 if(key!==revisionDrive){
  revisionDrive=key;
  window.dispatchEvent(new CustomEvent('drive-frame',{detail:drive}));
 }
 if(!paint)paint=requestAnimationFrame(paintFrame);
}
function paintFrame(){
 paint=0;
 const online=ws?.readyState===1;
 const stale=!online||d.mode!=='tcp'||!d.f||performance.now()-last>=1000||!d.tcp_connected||d.device_status?.online!==true;
 const f:Partial<Reading>=stale?{}:d.f,locked=stale||d.partial,m:Packet['metrics']=stale?{}:d.metrics;
 const state=stale?(online&&d.tcp_connected?'SYNCING':'LINK LOST'):d.state;
 const current=stale?undefined:d.current_alarm;
 $('condition').dataset.level=current?current.level:stale||['STOP','SENSOR FAULT'].includes(state)?'error':state==='CHECK'?'warn':state==='GO'?'ok':'info';
 $('link').dataset.level=stale?'error':'ok';

 $('rec').dataset.level=d.record?'active':'info';
 put('transport',!online?'Server offline':d.tcp_connected?(stale?'TCP syncing':'TCP online'):d.tcp_attempts?'TCP retry '+d.tcp_attempts:'TCP waiting');
 put('device',stale?'ESP32-S3':(d.device_status.device_id+' · v'+d.device_status.fw));
 $('transport').dataset.level=online&&d.tcp_connected?'ok':'error';
 window.spindle?.update(f,d.wave,stale,d.state,d.note,d.alarm);
 const advisory=state==='STOP'&&d.auto_stop===false&&f.motor_running;
 put('state',advisory?'Vibration fault':state.charAt(0)+state.slice(1).toLowerCase());
 if(!stale&&state!=='LEARNING')put('note',d.alarm?d.alarm.reason+' '+d.alarm.action:d.note);
 if(!stale&&state==='LEARNING')put('note','Record a verified healthy run at this speed and load to establish a baseline.');
 put('link',!online?'Reconnecting':!stale?'ESP32-S3 online':d.tcp_connected?'Telemetry delayed':d.tcp_attempts?'No ESP32 response':'Finding ESP32');
 put('sensors',stale?'':[f.accel_valid?'MPU OK':'MPU offline',f.rpm_valid?'Tach OK':state==='SETTLING'?'Checking shaft':'Tach fault',f.current_valid?'Current OK':'Current invalid'].join(' / '));
 put('rateInfo',!stale&&d.device_status.sample_hz?fmt(d.device_status.sample_hz,1)+' Hz':'');
 put('netInfo',!stale&&d.device_status?.wifi_rssi!=null?'Wi-Fi '+d.device_status.wifi_rssi+' dBm / '+(d.ping_ms??'—')+' ms':'');
 put('loss',stale||!d.total?'':'Loss '+fmt(100*d.lost/d.total,2)+'%');
 put('rec',!online?'Disconnected':d.record?'Recording':'Not recording');
 if(current){
  put('state',current.level==='warn'?'Current warning':'Overcurrent error');
  put('note',current.reason+' '+current.action+(d.alarm?' '+d.alarm.reason:''));
 }
 if(stale){
  const signal=d.last_rssi!=null&&!d.tcp_state?.includes('dBm')?' · last Wi-Fi '+d.last_rssi+' dBm':'';
  put('note',!online?'Dashboard disconnected. Reconnecting…':d.tcp_connected?'TCP connected. Waiting for fresh measurements.':(d.tcp_state||'Connecting to ESP32')+signal);
 }
 if(d.sessions&&revision!==d.sessions.join()){
  revision=d.sessions.join();$('sessions').replaceChildren();
  d.sessions.slice().reverse().forEach(s=>$('sessions').add(new Option(new Date(+s/1e6).toLocaleString(),s)));links();
 }
 const disable={learn:locked||!d.ready||d.known||d.learning,
  save:locked||!d.learning||d.count<d.minimum,cancel:locked||!d.learning,reset:locked||!d.known,
  record:stale||d.record,finish:!online||!d.record};
 for(const [id,v] of Object.entries(disable))($(id) as HTMLButtonElement).disabled=!!v;
 put('recordInfo',(d.record?'Recording · ':'')+(stale?'Waiting for live measurements':d.partial?'RPM and current only · Vibration unavailable':'Waveform, spectrum, speed, current and RMS'));
 window.syncMenus?.();
 const fixed=m.rms==null?'—':m.rms>d.fixed?'ALARM':'OK';
 put('compare',stale||d.partial?'':('Fixed limit '+d.fixed+' g  /  '+fixed+(m.z?'   /   Max z '+fmt(Math.max(...m.z),1):'')));
 // Raw GPIO edges accumulate even when the tachometer rejects the signal.
 const speedDetail=stale?'No telemetry':state==='SETTLING'?'Drive off · Checking shaft':!f.rpm_valid?'Tachometer signal invalid':
  f.tape_active===true&&!f.motor_running?'Tape detected':
  !f.motor_running?(f.rpm?'Drive off · Pulses detected':'Drive off'):
  (f.target_duty?'Manual PWM':'Target '+fmt(f.target_rpm,0)+' rpm')+' / '+fmt(f.tach_pulses,0)+' passes';
 const mic=d.device_status;
 const hasAudio=!stale&&mic?.mic_ok===true&&typeof mic.mic_dbfs==='number'&&Number.isFinite(mic.mic_dbfs);
 const micText=hasAudio?fmt(mic.mic_dbfs,1):stale?'Offline':mic?.mic_diag==='Disabled'?'Disabled':'No signal';
 const readings=[['Spindle speed',fmt(f.rpm_valid?f.rpm:null,0),'rpm',speedDetail],
 ['Vibration RMS',fmt(m.rms,4),'g','Peak '+fmt(m.peak,4)+' g'],
 ['Supply current',fmt(f.current_valid===false?null:f.current_avg_a,3),'A',f.current_valid===false?'Invalid input'+(f.current_mv!=null?' · '+f.current_mv+' mV':''):'Peak '+fmt(f.current_peak_a,3)+' A'],
 ['Microphone',micText,hasAudio?'dBFS':'',stale?'No telemetry':d.device_status?.mic_diag||(d.device_status?.mic_ok?'I2S sound level':d.device_status?.mic_dbfs===undefined?'Disabled':'No I2S signal')],
 ['Motor PWM',fmt(f.motor_duty,1),'%',stale?'No telemetry':f.target_duty?'Target '+fmt(f.target_duty,0)+'%':f.motor_armed?'Armed':'Disarmed']];
 readings.forEach(([title,v,u,line],i)=>{
  const list=$('metrics');
  if(!list.children[i]){
   const row=document.createElement('div');
   for(const type of ['span','strong','small'])row.append(document.createElement(type));
   list.append(row);
  }
  const [label,value,detail]=list.children[i].children;
  const invalid=!stale&&state!=='SETTLING'&&[f.rpm_valid,f.accel_valid,f.current_valid,true][i]===false;
  (list.children[i] as HTMLElement).dataset.level=invalid?'error':i===2&&current?current.level:'info';
  if(label.textContent!==title)label.textContent=title;
  if(detail.textContent!==line)detail.textContent=line;
  if(value.textContent!==v+u){
   const unit=document.createElement('em');unit.textContent=u;
   value.replaceChildren(v,...(u?[unit]:[]));
  }
 });
 put('coverage',stale?'':d.coverage.length+' bins saved');
 put('bins',stale?'':d.coverage.join(' | ')||'None yet');
 put('bin',stale||d.partial?'Unavailable':d.key+' · '+(d.known?'Reference available':d.learning?d.count+' / '+d.minimum+' windows':'No reference'));
 const needed=d.minimum||6;
 const learned=d.learning===d.key?d.count:0;
 $('progress').max=needed;
 $('progress').value=stale?0:d.known?needed:learned;
 const score=!stale&&d.ready&&d.known&&f.motor_running&&f.accel_valid&&f.rpm_valid&&f.current_valid?m.health_pct:undefined;
 const meter=$('healthMeter') as HTMLMeterElement;
 meter.hidden=score==null;
 if(score!=null)meter.value=score;
 const showLimit=score==null&&!stale&&!d.partial&&f.motor_running&&f.accel_valid&&m.rms!=null&&d.fixed>0;
 const ratio=showLimit?Math.round(100*m.rms!/d.fixed):0;
 put('healthTitle',showLimit?'Vibration vs limit':'Spindle health');
 put('healthPct',score!=null?score+'%':showLimit?ratio+'%':stale||d.partial?'Offline':!f.motor_running?'Idle':'Waiting');
 put('healthCount',stale||d.partial?'Waiting for live vibration':
  !f.motor_running?'Start to measure vibration':
  score!=null?'Compared with saved baseline · '+d.key:
  d.learning&&d.learning!==d.key?'Return to '+d.learning+' to continue learning':
  d.learning?'Baseline · '+learned+' / '+needed+' windows'+(learned===needed?' · Save in Sessions':''):
  !d.ready?'Health needs steady speed and one second of uninterrupted readings':
  !d.known?'Health needs a baseline. In Sessions, select Learn healthy, then Save.':
  'Waiting for a complete reference window');

 const wave=stale?[]:d.wave,fft=stale?[]:d.fft,range=Math.max(.02,...wave.flat().map(Math.abs))*1.12;
 const bands=hasAudio&&Array.isArray(mic.mic_bands)&&mic.mic_bands.length===8&&mic.mic_bands.every(Number.isFinite)?mic.mic_bands:[];
 const available=[!!wave.length,!!fft.length,...[0,1,2].map(i=>!stale&&d.history.some(row=>row?.[i]!=null)),!!bands.length];
 downloads.forEach((button,i)=>button.disabled=!available[i]);
 const audioMessage=bands.length?'Band centers in Hz · '+mic.mic_diag:stale?'Waiting for live audio':hasAudio?'Waiting for frequency bands':(mic?.mic_diag||'No microphone signal')+' · Check SD on GPIO14, SCK on GPIO13 and WS on GPIO15';
 put('audioStatus',audioMessage);
 chart('audio',[bands],-120,0,['88','177','354','707','1.4k','2.8k','5.7k','11k']);
 chart('wave',wave,-range,range,[0,25,50,75,100]);
 chart('fft',[fft],0,Math.max(.04,...fft)*1.14,[0,46,92,138,'184'],fft.length&&f.rpm_valid?[1,2,3].map(i=>f.rpm!*i/60):[]);
 for(const [i,id] of ['speed','current','rms'].entries()){
  const a=stale?[]:d.history.map(t=>t?.[i]);
  chart(id,[Array(300-a.length).fill(null).concat(a)],i===1?-.04:0,[3600,.8,.5][i],['−30','−20','−10','now']);
 }
 const history=JSON.stringify(d.events||[]);
 if(history===historyKey)return;
 historyKey=history;
 $('events').replaceChildren(...(d.events||[]).map(([t,s,n])=>{
  const row=document.createElement('div');for(const text of [t+' s',s,n]){
   const cell=document.createElement('span');cell.textContent=text;row.append(cell);
  }return row;
 }));
}
const tabs=[...document.querySelectorAll<HTMLAnchorElement>('nav a')];
function currentTab(){
 const bottom=scrollY+innerHeight>=document.body.scrollHeight-2;
 const active=bottom?tabs.at(-1):tabs.filter(a=>document.querySelector(a.hash)!.getBoundingClientRect().top<=80).at(-1);
 for(const a of tabs)if(a===active)a.setAttribute('aria-current','location');else a.removeAttribute('aria-current');
}
addEventListener('scroll',currentTab);currentTab();
addEventListener('resize',()=>{if(d.f)render()});
if(typeof IntersectionObserver!=='undefined'){
 const visible=new IntersectionObserver(entries=>{if(d.f&&entries.some(e=>e.isIntersecting))render()});
 document.querySelectorAll('.charts canvas,#orbit').forEach(c=>visible.observe(c));
}
setInterval(()=>{
 if(ws&&ws.readyState!==WebSocket.CLOSED&&performance.now()-received>5000){
  // Replace a hung browser socket even if its close handshake never finishes.
  const old=ws;
  old.onclose=null;
  old.close();
  last=-Infinity;
  connect();
  render();
 }
 put('clock',new Date().toLocaleTimeString());
 if(performance.now()-last>=1000&&!window.driveFrame?.stale)render();
},150);
addEventListener('model-ready',()=>{if(d.mode)render()});
connect();
}
