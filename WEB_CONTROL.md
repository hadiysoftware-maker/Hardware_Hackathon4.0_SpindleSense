# SpindleSense 1.6.8

## Local configuration

Run `python tools/pair.py` for a new board, then set the Wi-Fi credentials in `firmware/SpindleSense/config.h`. For an already paired board, restore its private headers instead. Keep both files outside Git.

## Local startup

From the repository root run `npm run start`. The installed Node runtime and Python virtual environment are used directly. No npm install is needed for the prebuilt dashboard. The launcher checks the web page and API at http://127.0.0.1:3000/ (also available on 8765) before opening the default browser. FastAPI serves the web UI and WebSocket together.

- Use `npm run start -- --no-open` for terminal logs without opening another browser tab.
- Ctrl+C stops a server started by this terminal. A second launcher attaches to the running service and Ctrl+C only ends that monitor.
- The server looks up the paired ESP32 in the Windows hotspot's local address table on each connection attempt. It connects on TCP port 8766 and verifies the board's signed frames and device ID. Set SPINDLE_ESP_MAC to your ESP32 Wi-Fi MAC for automatic Windows discovery. SPINDLE_ESP_HOST overrides discovery. The dashboard may start before the board.
- `SPINDLE_WEB_PORT` defaults to 3000 and `SPINDLE_PORT` defaults to 8765. The two loopback listeners share one process, one hardware connection and the operator lock. If 3000 is busy the launcher uses the API port.
- The console prints state transitions and a 15-second stream summary when data is fresh. Red signals errors, yellow warnings, green readiness, magenta active states and cyan information. Redirected logs have no color codes. Sessions shows the latest 100 events with paging, category, severity and text filters. The local /health endpoint includes the latest 48 transitions.
- The server pushes each new reading and sends an idle update every half second. Drive controls lock after one second without fresh hardware telemetry. Browser retries back off from 250 ms to 5 seconds.

Keep the hotspot private. Firmware uses binary TCP frames with a fresh session key, sequence checks and HMAC-SHA256 authentication. Payloads are unencrypted. The backend reads the device key from `firmware/SpindleSense/link_key.h`. Preserve that file privately with config.h and the compiled binaries. Replacing the key requires provisioning both ends.

## Firmware

Source is firmware/SpindleSense/SpindleSense.ino. This build uses the ESP32-S3 4 MB profile, hardware USB CDC at boot, default partition scheme and no PSRAM. Firmware version 1.6.8 includes MPU-6050, optical tachometer, analog current monitoring, RGB LED, buzzer and TB6612FNG control. The I2S microphone reports a sound level if a signal is available.

Verify the current sensor and divider against config.h before motor commissioning. Invalid current input blocks arming. The ADC value in millivolts is shown when invalid. An idle tachometer reporting zero still needs a pulse test. See the build and checkout instructions in the README.

## Connection recovery

SETTLING means the drive is off and the optical input is being checked. Start stays locked until the sensor is quiet. Three seconds of continuous invalid idle feedback produces a fault. Running faults remain immediate.

The dashboard shows **Finding ESP32** while waiting for a paired address. **TCP retry** means the server has an address and is trying to establish a session. A hotspot entry can remain visible while the board is unreachable. The condition panel identifies the stage that failed. Any signal strength shown during an outage is the last reading received.

The sender allows 5.5 seconds for a stalled frame only when stationary and disarmed, and 1.2 seconds otherwise. The server waits up to 7 seconds between idle frames. Data freshness and the two-second motor heartbeat remain independent. After losing an authenticated peer for 20 seconds, an idle board tries one Wi-Fi reassociation. During congestion, newer unsent measurements replace older ones. The server filters delayed bursts before refreshing controls. In Sessions, filter by connection to see the firmware's last close reason and cumulative send retries since boot. Multiple retries can occur during one stall.

After a lost connection, the dashboard waits for fresh measurements. Reconnection never repeats a Start command.

## Web control

The updated server and firmware are both required. The drive starts disarmed. Connection and reconnection do not command motion. Keep motor power disconnected until the motor, driver ratings, mounting, guards and independent physical cutoff have been verified. Software stop and the heartbeat are not emergency stops or overload protection.

Once the rig is verified, select 750 to 3300 rpm and press Start. The ESP32 validates the sensors, stationary shaft and target, then arms and starts in one operation. The server never retries Start. Stop disarms the drive. To adjust a running target, enter the new value and press Enter.

Auto-stop defaults to on. For a running drive the server checks the magnitude of each valid filtered supply current reading at approximately 10 Hz. Above 1.000 A it sends a diagnostic stop and records an error. With auto-stop off, the controlling operator gets a warning and can stop manually. The peak display is separate. The current rule works during vibration learning and depends on live telemetry. It cannot catch every brief spike or replace electrical protection.

Warning and stop alarms beep for up to six seconds per continuous alarm. The LED and fault indication remain active. A cleared alarm can trigger a new six-second window. Test buzzer uses a six-second pattern and stops immediately on Start.

The vibration spectrum uses acceleration in g. The microphone reads both I2S channels at 32 kHz. A GPIO14 all zero message means the ESP32 received zero samples on both slots. Verify the microphone SD connection to GPIO14, SCK to GPIO13, WS to GPIO15, power, ground and channel selection.

Vibration auto-stop uses the same checkbox. A severe adaptive alarm requests a stop when checked. When unchecked, the same alarm highlights the suspected components while the motor continues under operator control. Only the controlling tab can change this setting during a run. A warning alone does not stop the motor. Diagnosis requires a saved healthy reference for the operating condition. See Vibration decisions and Motor stops in the event log for the reason and outcome.

The controlling tab sends heartbeats every 400 ms. Missing heartbeats for two seconds, TCP loss, invalid sensor feedback or driver failure stop the motor in both modes. The dashboard cannot verify physical standstill.

## Manual PWM

The TB6612FNG channel A uses GPIO7 for 20 kHz, 10-bit PWMA and GPIO9/GPIO8 for AIN1/AIN2 with forward direction only. The project assumes STBY is externally pulled high. The dashboard's Manual · PWM choice requires the matching firmware to report a ready PWM peripheral. This flag cannot detect an attached driver or motor.

Select Manual PWM, choose a whole percentage from 1 to 85 and click Start PWM. Duty ramps at up to 40 percentage points per second. Stop before switching between RPM and duty.

The tachometer remains mandatory. Direct duty does not regulate speed or limit current. Verify the motor's starting and stall current against the [Toshiba TB6612FNG datasheet](https://toshiba.semicon-storage.com/info/datasheet_en_20141001.pdf?did=10660) and the specific board and supply before powered testing. The dashboard's motor duty is the software output setting. The motor wiring and actual voltage require independent verification.

## Motor stop history

Open Sessions and choose Motor stops, or click Last stop in Motor control. Each recorded trip shows the server observation time, reason, measured rpm, commanded duty, heartbeat age and ESP32 uptime at shutdown. The ESP32 retains the latest stop in RAM until reboot. The server stores received stops in data/hardware/hardware.sqlite and ignores duplicates. If several stops occur while the dashboard is disconnected, only the most recent can be recovered on reconnection. A missing connection is reported separately from a confirmed shutdown.

Tach loss means measured speed fell below 10 rpm after the 1.5 second startup grace. This can indicate actual loss of motion or missing tach pulses. An invalid tach signal is a separate input fault. For the other reasons, the log distinguishes operator Stop, expired arm window, disconnected browser or TCP link, heartbeat timeout, invalid sensors, PWM output failure, overspeed and diagnostic STOP. No live commands are issued by filtering history.

The hardware receiver uses the ESP32 device ID and boot session. It accepts fresh measurements from the authenticated TCP connection. If no vibration packets arrive it reports loss of telemetry and does not generate replacement samples. Recordings and baselines are stored in data/hardware.

## Next.js and TypeScript dashboard

One FastAPI/Uvicorn worker serves the prebuilt Next.js page, hardware WebSocket and event API. Keep one worker so only one controller manages the TCP session and operator lock. The 3D model loads separately from the motor controls.

After changing source files, run `npm ci` in ui if dependencies are missing. Run `npm run build` from the workspace root. The postbuild script copies the export into dashboard and replaces index.html last. Refresh the dashboard when disarmed. Use `npm run start` for normal operation.

## Vibration condition and indicators in 1.6.8

Spindle health is a relative condition index, not remaining life or a safety rating. It requires six verified healthy one-second windows at matching speed and load. The largest upward robust deviation across vibration RMS, 1×, 2×, 3× and 140–184 Hz energy maps linearly between 1, 4, 8 and 12 deviations and 100%, 75%, 35% and 0%, clamped at both ends. These are engineering defaults awaiting rig validation. The existing sustained alarm rules remain independent.

The LED is red when stopped or faulted, green when running normally, yellow for CHECK and blue for LEARNING. Test buzzer requests a six-second pattern while stopped and disarmed. The seven-second cooldown limits repeated tests. Acknowledgement confirms the output command, not audible sound.
