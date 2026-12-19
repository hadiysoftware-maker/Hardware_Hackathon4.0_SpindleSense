# SpindleSense walkthrough

Narration uses a synthesized voice. The images show prototype photographs and software captures.

## SpindleSense

How do we spot a change in spindle vibration before a cut goes wrong? We built a bench rig that compares vibration at similar speeds and loads.

## Inside the rig

An ESP32 S3 reads the sensors and sends signed packets over local Wi-Fi. A Python service analyses them and feeds the browser dashboard.

## One stripe per turn

Look at the white stripe on the black shaft sleeve. A reflective optical sensor reads one marker per revolution to measure spindle speed.

## Reading the marker

Here the marker is facing the sensor. The second green light comes on. The controller uses the time between pulses to estimate revolutions per minute.

## Reading vibration

This plot comes from the three-axis accelerometer. A one-second window shows vibration by frequency. The microphone is separate and still needs a wiring check.

## When the link drops

This is the dashboard with the link down. It hides stale readings and locks the drive controls. Reconnecting alone never starts the motor.

## From signal to action

A verified healthy run establishes a baseline. The dashboard can request a stop on severe vibration or filtered current above one amp. The physical cutoff remains essential.
