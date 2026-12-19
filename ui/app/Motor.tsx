'use client';
import {useEffect,useState} from 'react';

import type {DriveFrame} from './types';
export default function Motor(){
 const [data,setData]=useState<DriveFrame>({stale:true,f:{}});
 const [cooling,setCooling]=useState(false);
 useEffect(()=>{
  if(!cooling)return;
  const timer=setTimeout(()=>setCooling(false),7000);
  return ()=>clearTimeout(timer);
 },[cooling]);
 const [requested,setRequested]=useState(false);
 const [notice,setNotice]=useState('');
 const [autoStop,setAutoStop]=useState(true);
 const [direct,setDirect]=useState(false);
 const [values,setValues]=useState({rpm:'750',pwm:'1'});
 useEffect(()=>{
  const update=(e:CustomEvent<DriveFrame>)=>setData(e.detail);
  window.addEventListener('drive-frame',update);
  if(window.driveFrame)setData(window.driveFrame);
  return ()=>window.removeEventListener('drive-frame',update);
 },[]);
 const {f,stale,online,transport,operator,state,ack,lastStop}=data;
 const armed=!!f.motor_armed, running=!!f.motor_running;
 useEffect(()=>{
  if(armed||stale||data.starting)setRequested(false);
  if(stale)setAutoStop(true);
 },[armed,stale,data.starting]);
 useEffect(()=>{
  if(!requested)return;
  const timer=setTimeout(()=>setRequested(false),2000);
  return ()=>clearTimeout(timer);
 },[requested]);
 const starting=!!data.starting||requested;
 const locked=armed||running||starting;
 const pwm=running?!!f.target_duty:direct;
 const unit=pwm?'pwm':'rpm';
 const value=values[unit], min=pwm?1:750, max=pwm?85:3300;
 const valid=Number.isInteger(+value)&&+value>=min&&+value<=max;
 const target=pwm?f.target_duty:f.target_rpm;
 const ready=!stale&&transport&&f.driver_ready&&f.current_valid&&f.accel_valid&&f.rpm_valid&&state!=='STOP';
 const stationary=f.rpm===0;
 const idle=ready&&!locked&&stationary&&state==='IDLE';
 const canStart=idle&&valid&&data.oneClick&&data.boot!=null;
 const editable=!locked||!!(running&&ready&&operator);
 const speed=typeof f.rpm==='number'?f.rpm.toFixed(1)+' RPM':'unknown speed';
 function set(e:React.ChangeEvent<HTMLInputElement>){setValues({...values,[unit]:e.target.value})}
 function start(){
  if(!canStart||data.boot==null)return;
  const sent=window.sendDrive?.('run',{mode:unit,target:+value,autoStop,boot:data.boot});
  setRequested(!!sent);
  setNotice(sent?'':'Start not sent. Wait for fresh readings.');
 }
 function stop(){
  setRequested(false);
  setNotice(window.sendDrive?.('stop')?'':'Stop not sent. Use the physical cutoff.');
 }
 function updateTarget(e:React.KeyboardEvent<HTMLInputElement>){
  if(e.key==='Enter'&&!e.repeat&&running&&editable&&valid&&target!==+value)
   window.sendDrive?.(unit,+value);
 }
 const message=!online?'Dashboard reconnecting. Targets stay local.':
   !transport?'Waiting for the ESP32 on Wi-Fi. Retrying automatically.':
   stale?'Waiting for fresh ESP32 readings. Controls locked.':
   !f.driver_ready?'Drive locked. PWM driver unavailable.':
   !f.accel_valid?'Drive locked. Check the MPU-6050.':
   !f.current_valid?`Drive locked. Check current sensor on GPIO10 (${f.current_mv??'—'} mV).`:
   state==='SETTLING'?'Checking for motion. Start unlocks after a quiet second.':
   !f.rpm_valid?'Tachometer signal invalid. Check GPIO2. Both modes require valid feedback.':
   state==='STOP'&&running&&data.autoStop===false?'Vibration fault. Motor running under manual control.':
   state==='STOP'?'Diagnostic stop active. Check the condition and stop log.':
   !ready?'Drive locked. Check sensor and driver status.':
   !data.oneClick?'Update ESP32 firmware to v1.6.2 to enable Start.':
   starting?'Starting drive. Waiting for motor feedback.':
   armed&&!operator?'Another window controls the drive.':
   running?'Press Enter in the target field to change speed. Stop disarms the drive.':
   armed?'Press Stop to disarm before starting again.':
   !stationary?'Waiting for 0 RPM. Measured '+speed+'.':
   !valid?'Choose a whole number from '+min+' to '+max+'.':
   'Check the rig and cutoff. Start runs the motor at the selected target.';
 return <section className="control">
  <div className="line"><h2>Motor control</h2><span id="controlMode" data-level={running||armed?'active':'info'}>{stale?'Unavailable':running?'Running':starting?'Starting':armed?'Armed':'Disarmed'}</span></div>
  <p id="driveInfo" role="status">{message}</p>
  <label style={{display:'flex',alignItems:'center',gap:8,fontSize:13}}>
   <input type="checkbox" style={{width:16,height:16,accentColor:'black'}} checked={armed||running||data.starting?data.autoStop!==false:autoStop}
    disabled={stale||starting||data.autoStop===undefined||(locked&&(!running||!operator))||
      (state==='STOP'&&data.autoStop!==false)}
    onChange={e=>{
      const checked=e.target.checked;
      if(running)window.sendDrive?.('auto_stop',checked?1:0);
      else setAutoStop(checked);
    }}/> Auto-stop on vibration or current fault
  </label>
  <small>{(armed||running||data.starting?data.autoStop===false:!autoStop)?'Severe vibration or current above 1 A gives a warning. Stop manually.':'Stops on severe vibration or supply current above 1 A.'} Sensor and connection failures still stop the drive.</small>
  <div id="driveModes" role="group" aria-label="Control mode">
   <button aria-pressed={!pwm} disabled={locked} onClick={()=>setDirect(false)}>Speed · RPM</button>
   <button aria-pressed={pwm} disabled={locked} onClick={()=>setDirect(true)}>Manual · PWM</button>
  </div>
  {pwm&&<p className="feedback">Manual duty still requires tachometer feedback. Below 10 rpm after 1.5 seconds, the drive shuts off.</p>}
  <div className="set"><label htmlFor="rpm">{pwm?'Duty cycle (%)':'Target RPM'}</label>
   <input id="rpm" type="number" min={min} max={max} disabled={!editable} value={value} onChange={set} onKeyDown={updateTarget} required/>
  </div>
  <input id="slider" type="range" aria-label={pwm?'Duty cycle':'RPM'} min={min} max={max} step="1" value={value||min} disabled={!editable} onChange={set} onKeyDown={updateTarget}/>
  <div className="ends"><span>{pwm?'1%':'750'}</span><span>{pwm?'85%':'3,300'}</span></div>
  <div className="commands">
    <button id="start" disabled={!canStart} onClick={start}>{starting?'Starting…':pwm?'Start PWM':'Start'}</button>
    <button id="stop" disabled={!online||!transport} onClick={stop}>Stop</button>
  </div>
  <div className="buzzerLine">
   <button disabled={!idle||!data.buzzer||state!=='IDLE'||cooling}
     onClick={()=>{if(window.sendDrive?.('buzzer_test'))setCooling(true)}}>
     {cooling?'Wait 7 s':'Test buzzer'}
   </button>
   <small>{stale?'Waiting for ESP32':!data.buzzer?'Requires firmware 1.5.0':!idle||state!=='IDLE'?'Idle and disarmed only':'6 s beep sequence'}</small>
  </div>
  <output id="ack">{stale?'':notice||ack}</output>
  {!lastStop?<div id="lastStop">{data.stale?'Waiting for stop history':'No recorded stops'}</div>:<a id="lastStop" href="#activity-section" onClick={()=>window.dispatchEvent(new Event('show-stops'))}><b>Last stop · {lastStop.time}</b><br/>{lastStop.value}</a>}
 </section>
}
