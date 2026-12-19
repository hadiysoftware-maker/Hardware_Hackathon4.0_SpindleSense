import Motor from './Motor';
import EventLog from './EventLog';
import Client from './Client';

export default function Dashboard(){
 return <>
  <link rel="preload" href="/rig.obj" as="fetch" crossOrigin="anonymous"/>
  <link rel="preload" href="/rig.mtl" as="fetch" crossOrigin="anonymous"/>
  {[500,600,700].map(weight=><link key={weight} rel="preload" as="font" type="font/woff2" crossOrigin="anonymous" href={'/vendor/fonts/montserrat-'+weight+'.woff2'}/>)}
  <Client/>

<header>
  <div className="wrap mast">
    <a className="brand" href="#overview" aria-label="SpindleSense overview">
      <svg width="34" height="34" viewBox="0 0 34 34" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="3.4">
        <path d="M2 13v8M7 8v18M12 3v28M17 9v16M22 3v28M27 8v18M32 13v8"/>
      </svg>SpindleSense
    </a>
    <nav aria-label="Dashboard sections"><a href="#overview">Overview</a><a href="#signals">Signals</a><a href="#sessions-section">Sessions</a></nav>
    <div className="inputs" id="device">ESP32-S3</div>
  </div>
</header>
<div className="strip"><div className="wrap status">
  <span id="badge">HARDWARE</span><span id="transport"></span><span id="link" role="status">Waiting</span><span id="sensors"></span><span id="rateInfo"></span><span id="loss"></span><span id="netInfo"></span><span id="rec"></span><time id="clock"></time>
</div></div>
<main className="wrap">
  <div className="workbench">
    <section className="machine" aria-label="3D inspection">
      <div className="toolbar">
        <h1>Spindle assembly</h1>
        <div className="tools">
          <button id="freeze" title="Pause or resume the animation">Pause</button>
          <button id="home" title="Reset view" aria-label="Reset view"><svg viewBox="0 0 24 24"><path d="M4 10a8 8 0 1 1 1 7M4 4v6h6"/></svg></button>
          <button id="expand" title="Expand" aria-label="Expand"><svg viewBox="0 0 24 24"><path d="M9 4H4v5M15 4h5v5M9 20H4v-5M15 20h5v-5"/></svg></button>
        </div>
      </div>
      <div id="viewport">
        <canvas id="assembly" tabIndex={0} aria-label="3D spindle. Drag to rotate, scroll to zoom, select a part to inspect."></canvas>
        <div className="annotation"><span id="motion">Loading model</span><span id="mounted"></span></div>
        <div id="faultMarker" hidden>
          <svg aria-hidden="true"><path id="leader"></path><circle id="targetA" r="4"></circle><circle id="targetB" r="4"></circle></svg>
          <div id="faultTag" role="status"><b id="faultName"></b><span id="faultLocation"></span></div>
        </div>
        <span id="pin" hidden></span>
        <div className="viewtools"><button id="closer" aria-label="Zoom in">+</button><button id="farther" aria-label="Zoom out">−</button></div>
        <canvas id="axes" aria-hidden="true" width="160" height="160"></canvas>
        <span className="speednote">Measured RPM · 1/30 speed</span>
      </div>
      <div className="viewbar">
        <div id="presets"><button data-view="front">Front</button><button data-view="rear">Rear</button><button data-view="side">Side</button><button data-view="top">Top</button><button id="ghost" aria-pressed="false">X-ray</button></div>
        <select id="parts" aria-label="Inspect a component"><option value="">Inspect a component…</option></select>
      </div>
      <div id="inspection"><div><span id="source">Hardware</span><strong id="affected"></strong><p id="explain">Waiting for live readings</p></div><button id="focusPart" hidden>Focus area</button></div>
    </section>
    <aside>
      <section id="condition">
        <h2>Adaptive condition</h2>
        <h3 id="state" aria-live="polite">Waiting</h3>
        <p id="note"></p>
        <div id="compare"></div><div className="healthLine"><span id="healthTitle">Spindle health</span><strong id="healthPct">—</strong></div>
        <meter id="healthMeter" min={0} max={100} value={0} hidden aria-label="Vibration condition percentage"/>
        <p id="healthCount">Vibration health unavailable</p>
      </section>
      <section className="readings">
        <h2>Telemetry</h2>
        <div id="metrics">
          {[['Spindle speed','rpm'],['Vibration RMS','g'],['Supply current','A'],['Motor PWM','%']].map(([label,unit])=>
            <div key={label}><span>{label}</span><strong>—<em>{unit}</em></strong><small>—</small></div>)}
        </div>
      </section>
      <Motor/>
    </aside>
  </div>
  <section className="chapter" id="signals">
    <div className="line"><h2>Signals</h2><a href="#overview">Back to overview</a></div>
    <div className="charts hardware">
      <section><div className="line"><h3>Vibration waveform</h3><small className="legend"><b>X</b><b>Y</b><b>Z</b> g / 100 ms</small></div><canvas id="wave"></canvas></section>
      <section><div className="line"><h3>Vibration spectrum</h3><small>Accelerometer · Peak g / Hz</small></div><canvas id="fft"></canvas></section>
      <section><div className="line"><h3>Spindle speed</h3><small>rpm / 30 s</small></div><canvas id="speed"></canvas></section>
      <section><div className="line"><h3>Supply current</h3><small>A / 30 s</small></div><canvas id="current"></canvas></section>
      <section><div className="line"><h3>Vibration RMS</h3><small>g / 30 s</small></div><canvas id="rms"></canvas></section>
      <section><div className="line"><h3>Microphone spectrum</h3><small>I2S · dBFS / Hz</small></div>
        <canvas id="audio" aria-label="Microphone power in eight octave bands"></canvas><small id="audioStatus"></small></section>
    </div>
    <div className="orbitrow"><div><h3>XY acceleration</h3><p>100 ms</p><div id="scale"></div><div id="order"></div></div>
    <canvas id="orbit" role="img" aria-label="XY acceleration orbit"></canvas></div>
  </section>
  <section className="chapter" id="sessions-section">
    <div className="line"><h2>Sessions</h2><a href="#overview">Back to overview</a></div>
    <div className="ops">
      <section>
        <div className="line"><h3>Healthy baseline</h3><small id="coverage"></small></div>
        <p id="bin"></p><progress id="progress" max="6" value="0"></progress>
        <div className="row"><button id="learn">Learn healthy</button><button id="save">Save</button><button id="cancel">Cancel</button><button id="reset">Reset bin</button></div>
        <details><summary>Saved conditions</summary><p id="bins"></p></details>
      </section>
      <section>
        <h3>Hardware recordings</h3>
        <p id="recordInfo">Record all five signals. Missing sensor values stay blank.</p>
        <div className="row"><button id="record">Record</button><button id="finish">End recording</button></div>
        <div className="row"><select id="sessions" aria-label="Session"></select></div>
        <div className="row"><a id="report" target="_blank" rel="noopener">View report</a><a id="downloadReport" download>Download HTML</a><a id="raw">Raw log</a></div>
      </section>
    </div>
    <EventLog/>
    <div className="line loghead"><h3>Condition history</h3><small>Device time</small></div>
    <div id="events"></div>
  </section>
</main>

 </>
}
