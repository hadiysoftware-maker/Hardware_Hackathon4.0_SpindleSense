'use client';
import {useEffect,useRef,useState} from 'react';
import Select from 'react-select';
import type {HardwareEvent} from './types';
const groups={'':'All events',stops:'Motor stops',vibration:'Vibration decisions',motor:'Drive and commands',sensors:'Sensors',connection:'Connections',system:'System'};
const levels={'':'All levels',error:'Errors',warn:'Warnings',active:'Active',ok:'Ready',info:'Information'};
function Filter({id,items,value,onChange}:{id:string;items:Record<string,string>;value:string;onChange:(key:string)=>void}){
 const options=Object.entries(items).map(([value,label])=>({value,label}));
 return <Select className={'menu-host menu-'+id} unstyled classNamePrefix="choice" instanceId={id}
   aria-label={id==='group'?'Event category':'Severity'} isSearchable={false}
   options={options} value={options.find(o=>o.value===value)} onChange={o=>onChange(o?.value??"")}/>
}
export default function EventLog(){
 const [group,setGroup]=useState(''),[level,setLevel]=useState(''),[text,setText]=useState('');
 const [rows,setRows]=useState<HardwareEvent[]>([]),[more,setMore]=useState(false),[message,setMessage]=useState('Loading events…');
 const [refresh,setRefresh]=useState(0),[before,setBefore]=useState(0);
 const box=useRef<HTMLDivElement>(null);
 function reset(category=''){setGroup(category);setLevel('');setText('');setBefore(0);setRefresh(n=>n+1);box.current!.scrollTop=0}
 useEffect(()=>{
  function changed(){if(box.current!.scrollTop<5){setBefore(0);setRefresh(n=>n+1)}}
  function stops(){reset('stops')}
  window.addEventListener('show-stops',stops);
  window.addEventListener('hardware-events',changed);
  return ()=>{window.removeEventListener('show-stops',stops);window.removeEventListener('hardware-events',changed)};
 },[]);
 useEffect(()=>{
  const ctrl=new AbortController();
  const timer=setTimeout(async()=>{
   try{
    const params=new URLSearchParams({group,level,q:text,before:String(before)});
    const response=await fetch('/events?'+params,{signal:ctrl.signal,cache:'no-store'});
    if(!response.ok)throw Error();
    const list=await response.json();
    if(ctrl.signal.aborted)return;
    setRows(old=>before?[...old,...list]:list);
    setMore(list.length===100);setMessage(!list.length&&!before?'No matching events.':'');
   }catch{if(!ctrl.signal.aborted)setMessage('Event history unavailable.')}
  },text?180:0);
  return ()=>{clearTimeout(timer);ctrl.abort()};
 },[group,level,text,before,refresh]);
 return <>
  <div className="line loghead" id="activity-section"><h3>Hardware event log</h3><small>Local server time</small></div>
  <div className="row filters">
   <Filter id="group" items={groups} value={group} onChange={v=>{setGroup(v);setBefore(0)}}/>
   <Filter id="level" items={levels} value={level} onChange={v=>{setLevel(v);setBefore(0)}}/>
   <input type="search" id="filterText" placeholder="Search reason, date or device" aria-label="Search events" value={text} onChange={e=>{setText(e.target.value);setBefore(0)}}/>
   <button onClick={()=>reset()}>Clear filters</button>
  </div>
  <div ref={box} id="activity">{message}{rows.map(r=><div key={r.id} data-level={r.level}><span>{r.time}</span><span>{r.name}</span><span>{r.value}</span></div>)}</div>
  {more&&<button id="older" onClick={()=>setBefore(rows.at(-1)!.id)}>Show older events</button>}
 </>
}
