export interface RunRequest {mode:'rpm'|'pwm';target:number;autoStop:boolean;boot:number}
export type DriveCommand = 'auto_stop'|'run'|'buzzer_test'|'rpm'|'pwm'|'arm'|'start'|'start_pwm'|'stop'|'keepalive'|'record'|'finish'|'reset'|'save'|'learn'|'cancel';
export interface Reading {
 motor_armed:boolean; motor_running:boolean; rpm:number; target_duty:number; target_rpm:number;
 motor_duty:number; driver_ready:boolean; accel_valid:boolean; rpm_valid:boolean; current_valid:boolean;
 current_mv:number; tach_pulses:number; tape_active?:boolean; current_avg_a:number; current_peak_a:number;
}
export interface HardwareEvent {id:number;time:string;name:string;value:string;level:string}
export interface DriveFrame {
 starting?:boolean; boot?:number; oneClick?:boolean; buzzer?:boolean;
 stale:boolean; f:Partial<Reading>; online?:boolean; transport?:boolean; operator?:boolean; autoStop?:boolean;
 state?:string; ack?:string; lastStop?:HardwareEvent|null;
}
export interface Alarm {label:string;reason:string;action:string}
export interface Packet {
 alarm?:Alarm; current_alarm?:Alarm & {level:"warn"|"error"};
 partial?:boolean; age:number; mode:string; f:Reading; changes:boolean; starting?:boolean; device_status:{one_click?:boolean;session_id?:number;mic_ok?:boolean;mic_diag?:string;mic_bands?:number[]|null;mic_dbfs?:number|null;buzzer_test?:boolean;online:boolean;device_id:string;fw:string;sample_hz:number;wifi_rssi:number};
 tcp_attempts?:number; last_rssi?:number|null; tcp_connected:boolean; tcp_state:string; link_state:string; record:unknown; operator:boolean; auto_stop?:boolean; ack:string;
 last_stop:HardwareEvent|null; state:string; note:string; metrics:{health_pct?:number;rms?:number;peak?:number;z?:number[]};
 wave:number[][]; fft:number[]; history:(number[]|null)[]; events:[number,string,string][];
 sessions:string[]; coverage:string[]; ready:boolean; known:boolean; learning:string|null; count:number; minimum:number;
 key:string; fixed:number; lost:number; total:number; ping_ms:number;
}
declare global {
 interface Window {
  driveFrame?:DriveFrame;
  sendDrive?:(cmd:DriveCommand,value?:number|RunRequest)=>boolean;
  syncMenus?:()=>void;
  spindle?:{update(f:Partial<Reading>,wave:number[][],lost:boolean,state:string,note:string,alarm?:Alarm):void};
 }
 interface WindowEventMap {'drive-frame': CustomEvent<DriveFrame>}
}

