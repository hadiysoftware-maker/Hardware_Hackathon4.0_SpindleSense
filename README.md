# SpindleSense

**Hardware Hackathon 4.0** &nbsp; / &nbsp; CNC spindle condition monitoring &nbsp; / &nbsp; ESP32-S3 + Python + Next.js

[Watch the 79-second walkthrough](docs/demo.mp4) · [Transcript](docs/demo-transcript.md) · [CAD](#mechanical-design) · [PCB fabrication files](pcb/spindlesense-gerbers.zip) · [Firmware](firmware/SpindleSense/SpindleSense.ino) · [Build](#build-and-run)

<table>
<tr><td width="33%"><img src="photos/motor-and-accelerometer.png" alt="Motor and blue accelerometer mounted on the prototype's top plate"></td><td width="33%"><img src="photos/reflective-marker.png" alt="Reflective marker on the spindle sleeve beside the optical sensor"></td><td width="33%"><img src="photos/marker-detected.png" alt="Second indicator illuminated as the marker reaches the sensor"></td></tr>
<tr><td>Motor and accelerometer</td><td>One marker per revolution</td><td>Optical sensor detects the marker</td></tr>
</table>

## What changed since the last healthy run?

A spindle can vibrate more simply because its speed or load changed. A workshop operator trying to diagnose a poor cut needs a comparison at a similar operating point. SpindleSense measures vibration, speed and supply current together, then compares a run with a healthy reference recorded on the same rig.

We built this bench prototype for CNC operators, teaching labs and makers who want to inspect a change in vibration before deciding what to check mechanically. The dashboard highlights candidate parts on a rotatable 3D assembly. A highlighted part is a starting point for inspection.

### Follow one measurement

1. **Measure.** An MPU-6050 samples three axes at a nominal 1 kHz. Each packet carries 100 samples. An optical detector measures the interval between passes of a single reflective strip.
2. **Transport.** The ESP32-S3 streams authenticated frames over local Wi-Fi TCP. Python checks sequence and timing and pairs vibration with drive telemetry. A WebSocket feeds the local dashboard.
3. **Compare.** The analyser removes the mean from each axis and computes the spectrum over one second. It compares RMS, the first three rotation orders and the 140–184 Hz band against a saved reference for the speed and load.
4. **Act.** With auto-stop enabled, a severe vibration alarm or filtered current magnitude above 1 A requests a stop. With it disabled, those events warn the operator. Drive, sensor and communication protections remain active. Events record the stop reason.
5. **Review.** Sessions save local binary data and standalone HTML reports with plots. A gap in the stream invalidates the analysis window.

| A measured vibration spectrum | Dashboard during a connection loss |
| --- | --- |
| [![Accelerometer spectrum in g](docs/vibration.png)](docs/vibration.png) | [![3D dashboard with controls locked while the device is unavailable](docs/dashboard.png)](docs/dashboard.png) |

At 3,300 rpm the shaft turns 55 times per second. The first three rotation orders are 55, 110 and 165 Hz. Their relative strength can help guide an inspection. The microphone has its own I²S spectrum in dBFS and does not supply the vibration plot.

## Mechanical design

| Assembly | STEP | Original STL | Overall extents in mm |
| --- | --- | --- | --- |
| Main body | [main-body.step](cad/main-body.step) | [main-body.stl](cad/main-body.stl) | 210 × 140 × 168 |
| Test cartridges | [test-cartridges.step](cad/test-cartridges.step) | [test-cartridges.stl](cad/test-cartridges.stl) | 129.5 × 105.5 × 28 |

The STEP files were converted from the supplied meshes in FreeCAD 26.3, interpreting coordinates as millimetres. Reopening them returned 27 and 17 valid solids respectively. They preserve the triangular faces. Original parametric features, manufacturing tolerances and assembly clearances require independent verification. The dashboard uses a separate [lightweight visualization model](ui/public/rig.obj).

## Electronics and bill of materials

[Download the EasyEDA Pro fabrication archive](pcb/spindlesense-gerbers.zip) · [Layer and drill inventory](pcb/README.md) · [Firmware pin definitions](firmware/SpindleSense/pins.h)

| Qty | Part | Function and connection |
| ---: | --- | --- |
| 1 | PCB Cupid Glyph ESP32-S3 | Controller, USB programming and 2.4 GHz Wi-Fi |
| 1 | MPU-6050 / GY-521 | Top plate vibration. SDA GPIO4, SCL GPIO5 |
| 1 | Reflective IR sensor and one stripe | Tachometer output GPIO2 |
| 1 | Analog current sensor and divider | GPIO10. Firmware assumes 185 mV/A before two 10 kΩ divider resistors |
| 1 | ICS-43434 breakout | I²S bit clock GPIO13, data GPIO14, word select GPIO15, L/R to GND for left |
| 1 | TB6612FNG driver | Channel A. PWMA GPIO7, AIN1 GPIO9, AIN2 GPIO8. STBY pulled up on the PCB |
| 1 | Common-anode RGB LED | Red GPIO17, green GPIO16, blue GPIO18 |
| 1 | Active buzzer and transistor stage | GPIO6 via Q1 |
| 1 set | Rig and drive | DC motor, coupling, shaft, bearing supports, frame, fasteners and cartridges |
| 1 set | Power and wiring | USB data cable, matched motor supply, independent physical cutoff, connectors and common ground |

This is the prototype-level BOM. Confirm the fitted current sensor, divider, motor ratings, input levels and component values against your board before powering it.

<p><img src="photos/esp32-wiring.jpg" width="36%" alt="ESP32-S3 header wiring during bring-up"> <img src="photos/microphone-mount.png" width="36%" alt="Green microphone board behind the spindle and bearing support"></p>

## Build and run

Use a Windows host with Python 3.12, Node.js 22 or newer, npm, Arduino CLI and the Espressif ESP32 board package 3.3.12. The dashboard export is included. Run these commands in PowerShell from the repository root.

### 1. Assemble and inspect

With power disconnected, mount the frame, bearing supports and shaft. Align the motor and coupling, fit one marker and position the optical sensor to detect one pass per turn. Secure the accelerometer rigidly to the top plate. Secure the microphone clear of moving parts and route the cables away from the rotating assembly.

Keep motor power isolated for programming and sensor checkout. Verify the mechanical guard, driver ratings, supply protection and physical cutoff before any powered run. A browser button or software threshold cannot replace the independent cutoff.

### 2. Configure a new board

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe tools\pair.py
```

The [pairing utility](tools/pair.py) creates local `config.h` and `link_key.h` files without replacing existing ones. Enter the hotspot SSID and password in `firmware/SpindleSense/config.h`. For a previously paired board, restore its own private files instead. The server and board must share the same key.

### 3. Compile and upload

```powershell
arduino-cli core list
arduino-cli board list
$board = 'esp32:esp32:esp32s3:FlashSize=4M,PartitionScheme=default,USBMode=hwcdc,CDCOnBoot=cdc,PSRAM=disabled'
arduino-cli compile --fqbn $board --output-dir build firmware\SpindleSense
```

Check the USB port and target board first. With the shaft stationary and motor power disconnected, replace `COM_PORT` with your actual port and flash the board.

```powershell
arduino-cli upload -p COM_PORT --fqbn $board --input-dir build firmware\SpindleSense
```

### 4. Start the dashboard

Connect the board to your hotspot. Set the board address from the hotspot client list in the same PowerShell window. The example address below is illustrative.

```powershell
$env:SPINDLE_ESP_HOST = '192.168.137.100'
npm run start
```

Open [localhost on port 3000](http://127.0.0.1:3000/). For automatic discovery on Windows, remove the host override and set `SPINDLE_ESP_MAC` to your board's Wi-Fi MAC before starting. TCP uses port 8766. Keep the network private. Frames are authenticated and their payloads are unencrypted.

### 5. Check the instruments

- Confirm fresh telemetry, zero PWM and a disarmed drive. Check the stationary current offset. The tachometer must register one marker per turn during controlled checkout.
- **Signals** separates acceleration in g from microphone levels in dBFS. A missing audio signal leaves the microphone plot empty.
- **Sessions → Learn healthy** collects six stable one-second windows at a verified healthy operating point. Select **Save** to persist that reference. Repeat for other operating conditions.
- **Overview** shows a relative health score only with a matching reference. Before that, **Vibration vs limit** reports measured RMS divided by 0.075 g. A value above 100% means the fixed comparison level was exceeded.
- **Stop** disarms the drive. Reconnecting never repeats a Start command. See the [operator guide](WEB_CONTROL.md) for alarms, recovery and controls.

## Reproduce the software checks

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
npm --prefix ui ci
npm run build
```

The test suite exercises frame validation, reconnects, stale data, current trips, operator ownership, health calculations and reports. The dashboard build exports static assets to `dashboard/`. The [Python service](backend/main.py), [signal analysis](backend/analysis.py), [TypeScript UI](ui/app/) and [firmware](firmware/SpindleSense/) are included.

## What remains unverified

- **Audio.** The last microphone check reported an undriven SD line on GPIO14. Audio capture, recovery and band analysis are implemented. Valid microphone data is still unconfirmed.
- **Health.** Scores are relative to local reference runs. The submission includes no personal recordings or learned baselines. Fault localization is heuristic and has no validated accuracy or remaining-life estimate.
- **Control.** The current rule uses filtered telemetry at approximately 10 Hz. Short transients can be missed. The prototype has experienced Wi-Fi interruptions and invalid high-speed tachometer readings. Motor protection remains independent of the optional alarm setting.
- **Submission material.** The EasyEDA public project URL and team group photo are outstanding. The [walkthrough](docs/demo.mp4) uses still photographs, real dashboard captures and synthesized narration.

## Development record

Firmware development used OpenAI ChatGPT/Codex. The team did not use CraftifAI FirmGen, so there is no FirmGen chat export or task-list history. The [development notes](docs/development.md) describe the actual implementation and verification work.
