# Development record

This is a retrospective written from the prototype code and bench checks. The team used ChatGPT/Codex for coding assistance. There was no FirmGen session.

| Iteration | Problem observed | Change | Evidence |
| --- | --- | --- | --- |
| Optical speed sensing | False pulses and speed loss | Use one reflective marker, validate timing and log missing pulses | [Filter](../firmware/SpindleSense/tach_filter.h) · [Marker photo](../photos/marker-detected.png) |
| Remote control | Separate commands complicated recovery | Validate a single Start request and retain manual Stop and link interlocks | [Drive logic](../firmware/SpindleSense/SpindleSense.ino) |
| 1.6.3 | Short TCP writes interrupted telemetry | Resume partial frames, drop old unsent readings and skip delayed bursts | [TCP tests](../tests/test_tcp.py) |
| 1.6.4 | Current exceeded the operator threshold | Check the magnitude of filtered current against 1 A and report a stop or a warning | [Drive tests](../tests/test_drive.py) |
| 1.6.5–1.6.6 | Alarm state could persist across disarm | Bound the buzzer window to six seconds and separate the indicator from the next validated Start | [Indicators](../firmware/SpindleSense/indicators.cpp) |
| 1.6.7 | Microphone and accelerometer were easy to confuse | Display separate spectra and check both I²S channels for valid samples | [Microphone code](../firmware/SpindleSense/microphone.cpp) |

## Idle connection update

Version 1.6.8 gives idle TCP traffic a longer retry window. A brief optical transition now shows a motion check while the interlock remains active.

## Bench observations

- After flashing 1.6.7, the local dashboard received 185 vibration bins while the microphone reported an undriven SD line. No substitute sound level was generated.
- A previous bench run recorded a diagnostic stop at 1.135 A with auto-stop enabled. This is an observation from one run, not a measurement of trip latency.
- Connection loss and invalid tachometer states can disarm the drive regardless of the optional vibration and current setting.

## Submission checks

The public copy passed 31 Python tests. The original workspace also contained a legacy MQTT launcher test. The submission uses direct TCP and omits that launcher and test. The STEP conversions were read back in FreeCAD and the Gerber ZIP passed its integrity check. These checks do not establish electrical or mechanical fitness.
