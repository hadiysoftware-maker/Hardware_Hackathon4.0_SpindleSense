// No npm installation required. FastAPI serves both the UI and WebSocket.
const {spawn, spawnSync} = require('node:child_process');
const {existsSync} = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const windows = process.platform === 'win32';
const py = [root,path.dirname(root)].map(p => path.join(p,'.venv',windows?'Scripts/python.exe':'bin/python'))
  .find(existsSync) || (windows?'python':'python3');
const args = new Set(process.argv.slice(2));
const port = Number(process.env.SPINDLE_PORT || 8765);
if (!(port > 0 && port < 65536 && Number.isInteger(port))) throw Error('Invalid SPINDLE_PORT');
const webPort=Number(process.env.SPINDLE_WEB_PORT || 3000);
if(!Number.isInteger(webPort)||webPort<1||webPort>65535)throw Error('Invalid SPINDLE_WEB_PORT');
const url = 'http://127.0.0.1:'+port;
if ([...args].some(arg=>arg!=='--no-open')) {
  console.error('Only hardware mode is available. Optional flag --no-open');
  process.exit(1);
}
const palette = {ok:92,info:96,warn:93,error:91,active:95};
const color = process.stdout.isTTY && !('NO_COLOR' in process.env);
function log(label, message, level='info') {
  const prefix = '['+label.padEnd(10)+']';
  const line = prefix+' '+String(message).replace(/[\x00-\x1f\x7f-\x9f]/g,' ');
  console.log(new Date().toTimeString().slice(0,8),color ? '\x1b[1;'+palette[level]+'m'+line+'\x1b[0m' : line);
}
let child, closing=false, lastSummary=0, cursor=0;
function stop(code) {
  if (closing) return;
  closing=true;
  if(child && child.exitCode===null){
    // Windows delivers Ctrl+C to both processes. Let uvicorn flush recordings first.
    if (windows && code===0) setTimeout(()=>{if(child.exitCode===null)child.kill()},5000).unref();
    else child.kill('SIGTERM');
  }
  log('LAUNCHER', child?'Server shutdown requested':'Stopped monitoring. Existing server left running.', 'info');
  process.exitCode=code;
}
for (const signal of ['SIGINT','SIGTERM']) process.on(signal,()=>stop(0));
const wait = ms => new Promise(resolve=>setTimeout(resolve,ms));
async function health() {
  const response = await fetch(url+'/health',{signal:AbortSignal.timeout(1600)});
  if (!response.ok) throw Error('Port '+port+' is occupied. Check for an older server.');
  const h=await response.json();
  if (h.application!=='SpindleSense') throw Error('Unexpected service at '+url);
  return h;
}
function show(h) {
  const events=cursor===0 ? [...new Map(h.changes.map(e=>[e.name,e])).values()].sort((a,b)=>a.id-b.id) : h.changes;
  for (const event of events) {
    if(event.id<=cursor) continue;
    cursor=event.id;
    log(event.name,event.value,event.level);
  }
  if (Date.now()-lastSummary>=15000 && h.age_ms!==null && h.age_ms<1000){
    lastSummary=Date.now();
    log('STREAM','Age '+h.age_ms+' ms | '+(h.hz??'-')+' Hz | loss '+(h.loss??'-')+'% | ping '+(h.ping??'-')+' ms | '+h.clients+' web client(s)', h.age_ms>=1000?'warn':'info');
  }
}
async function start(){
  if(!existsSync(path.join(root,'dashboard','_next','static'))||!existsSync(path.join(root,'dashboard','index.html'))){
    log('WEB','Building Next.js');
    const build=spawnSync(process.execPath,[process.env.npm_execpath,'run','build'],{cwd:path.join(root,'ui'),stdio:'inherit'});
    if(build.status!==0)throw Error('Dashboard build failed. Run npm ci in ui.');
  }
  if (typeof fetch==='undefined') throw Error('Node 18 or later required');
  log('LAUNCHER','ESP32-S3 / Direct Wi-Fi TCP');
  let h;
  try {h=await health()} catch(e) {
    if (e.cause?.code!=='ECONNREFUSED') throw e;
  }
  if (!h && !closing) {
    log('SERVER','Starting FastAPI and WebSocket');
    child=spawn(py,['-u','serve.py',String(port),String(webPort)],{
      cwd:path.join(root,'backend'),stdio:'inherit',env:process.env});
    child.on('error',e=>{log('SERVER',e.message,'error');stop(1)});
    child.on('exit',code=>{if(!closing){log('SERVER','Exited with code '+code,'error');stop(1)}});
    for(let i=0; i<150 && !closing && !h; i++){
      await wait(150);
      try {h=await health()}catch(e){if(e.cause?.code!=='ECONNREFUSED')throw e}
    }
    if(closing)return;
    if(!h)throw Error('Server readiness timed out');
  } else if(closing)return;
  else log('SERVER','Reusing running server. Ctrl+C detaches this monitor.','info');
  log('SERVER','Ready | '+h.mode.toUpperCase()+' | /ws','ok');
  if(h.mode!=='tcp') throw Error('A different server is using the dashboard port');
  let webUrl='http://127.0.0.1:'+webPort;
  try{
    const info=await (await fetch(webUrl+'/health',{signal:AbortSignal.timeout(1500),redirect:'error'})).json();
    if(info.instance!==h.instance || info.application!==h.application)throw Error();
  }catch{log('WEB','Port '+webPort+' unavailable. Using '+url,'warn');webUrl=url}
  const page=await fetch(webUrl,{signal:AbortSignal.timeout(3000)});
  if(!page.ok || !(await page.text()).includes('SpindleSense'))throw Error('Dashboard failed readiness check');
  log('WEB','Next.js ready  '+webUrl+' | API '+url,'ok');
  show(h);
  if(!args.has('--no-open') && process.env.BROWSER!=='none'){
    const result=spawnSync(py,['-c','import webbrowser,sys;sys.exit(not webbrowser.open(sys.argv[1]))',webUrl],{timeout:5000});
    if(result.status!==0) log('WEB','Open '+webUrl+' manually','warn');
  }
  let failures=0;
  while(!closing){
    await wait(500);
    if(closing)break;
    try {
      const state=await health();
      if(state.instance!==h.instance){cursor=0;h=state;}
      if(failures)log('SERVER','Connection restored','ok');
      failures=0;show(state);
    }catch(e){
      if(++failures===1)log('SERVER','Health check failed. Retrying.','warn');
      if(failures>=8)throw e;
    }
  }
}
start().catch(e=>{log('ERROR',e.message,'error');stop(1)});
