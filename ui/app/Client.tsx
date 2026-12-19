'use client';
import {useEffect} from 'react';

import {initTelemetry} from './telemetry';
let initialized=false;
export default function Client(){
 useEffect(()=>{
  if(initialized)return;
  initialized=true;
  initTelemetry();
  import('../menus');
  import('./machine').then(m=>m.initMachine()).catch(()=>{document.getElementById('motion')!.textContent='3D unavailable · Check WebGL'});
 },[]);
 return null;
}
