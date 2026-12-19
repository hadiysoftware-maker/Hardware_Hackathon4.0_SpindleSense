#include "motor.h"
#include "pins.h"
#include "config.h"
#include <Arduino.h>
#include <math.h>

static constexpr uint32_t PWM_MAX_COUNTS = (1UL << MOTOR_PWM_RES_BITS) - 1;

static bool driverReady = false;
// A positive duty target selects open-loop control. Zero selects the RPM loop.
static float targetDutyPct = 0.0f;
static bool running = false;
static float targetRpm = 0.0f;
static float rampedTargetRpm = 0.0f;
static float currentDutyPct = 0.0f;
static float integralTerm = 0.0f;
static uint32_t lastUpdateMs = 0;
static uint32_t startMs = 0;
static bool tachLossFrozen = false;

static void writeDuty(float pct) {
  float clamped = constrain(pct, 0.0f, MOTOR_MAX_DUTY_PCT);
  currentDutyPct = clamped;
  uint32_t counts = (uint32_t)roundf((clamped / 100.0f) * (float)PWM_MAX_COUNTS);
  if (!ledcWrite(PIN_PWMA, counts)) {
    driverReady = false;
    motorStopImmediate();
  }
}

void motorInit() {
  // Safe OFF state immediately on boot (STBY is hardware pulled-up)
  pinMode(PIN_AIN1, OUTPUT);
  pinMode(PIN_AIN2, OUTPUT);
  digitalWrite(PIN_AIN1, LOW);
  digitalWrite(PIN_AIN2, LOW);
  driverReady = ledcAttach(PIN_PWMA, MOTOR_PWM_FREQ_HZ, MOTOR_PWM_RES_BITS)
                && ledcWrite(PIN_PWMA, 0);
  targetDutyPct = 0;

  running = false;
  targetRpm = 0.0f;
  rampedTargetRpm = 0.0f;
  currentDutyPct = 0.0f;
  integralTerm = 0.0f;
  tachLossFrozen = false;
  lastUpdateMs = millis();
}

void motorStart() {
#if !ENABLE_MOTOR
  return;
#endif
  if (!driverReady || running || (targetDutyPct == 0 && targetRpm < 750)) return;
  digitalWrite(PIN_AIN1, HIGH);
  digitalWrite(PIN_AIN2, LOW);
  if (!running) {
    running = true;
    startMs = millis();
    integralTerm = 0.0f;
    tachLossFrozen = false;
    lastUpdateMs = startMs;
    // Direct duty starts at zero without the RPM controller's starting pulse.
    if (targetDutyPct == 0) writeDuty(MOTOR_MIN_START_DUTY);
  }
}

void motorStopImmediate() {
  running = false;
  targetDutyPct = 0;
  targetRpm = 0;
  rampedTargetRpm = 0.0f;
  integralTerm = 0.0f;
  tachLossFrozen = false;
  if (!ledcWrite(PIN_PWMA, 0)) driverReady = false;
  currentDutyPct = 0.0f;
  digitalWrite(PIN_AIN1, LOW);
  digitalWrite(PIN_AIN2, LOW);
}

void motorSetTargetRpm(float rpm) {
  if (running && targetDutyPct > 0) return;
  targetDutyPct = 0;
  targetRpm = constrain(rpm, 0.0f, MOTOR_MAX_RPM);
}

bool motorDriverReady() { return driverReady; }
float motorGetTargetDuty() { return targetDutyPct; }
void motorSetTargetDuty(float pct) {
  if (!isfinite(pct) || pct < 1 || pct > MOTOR_MAX_DUTY_PCT) return;
  if (running && targetDutyPct == 0) return;
  targetRpm = 0;
  targetDutyPct = pct;
}

static void rampDuty(float desiredDuty, float dt) {
  float step = MOTOR_RAMP_PCT_PER_SEC * dt;
  writeDuty(currentDutyPct + constrain(desiredDuty - currentDutyPct, -step, step));
}

void motorUpdate(float measuredRpm, bool rpmValid) {
  uint32_t now = millis();
  float dt = (float)(now - lastUpdateMs) / 1000.0f;
  if (dt < 0.02f) return;
  lastUpdateMs = now;
  if (dt > 0.2f) dt = 0.2f;

  if (!running) {
    if (currentDutyPct > 0.0f) motorStopImmediate();
    return;
  }

  // Keep feedback protection active even without closed-loop speed control.
  if (!rpmValid || !isfinite(measuredRpm) || measuredRpm > MOTOR_MAX_RPM ||
      (now-startMs >= 1500 && measuredRpm < 10)) {
    motorStopImmediate();
    tachLossFrozen = true;
    return;
  }
  if (targetDutyPct > 0) {
    rampDuty(targetDutyPct, dt);
    return;
  }

  // Smooth target RPM ramp
  float maxRpmStep = (MOTOR_MAX_RPM * 0.5f) * dt;
  if (fabsf(targetRpm - rampedTargetRpm) <= maxRpmStep) {
    rampedTargetRpm = targetRpm;
  } else if (rampedTargetRpm < targetRpm) {
    rampedTargetRpm += maxRpmStep;
  } else {
    rampedTargetRpm -= maxRpmStep;
  }

  // Closed-loop PI with anti-windup
  float err = rampedTargetRpm - measuredRpm;
  float ffDuty = (rampedTargetRpm / MOTOR_MAX_RPM) * MOTOR_MAX_DUTY_PCT;
  float candidateInt = integralTerm + MOTOR_PI_KI * err * dt;
  candidateInt = constrain(candidateInt, -25.0f, 25.0f);

  float desiredDuty = ffDuty + MOTOR_PI_KP * err + candidateInt;
  if (desiredDuty >= 0.0f && desiredDuty <= MOTOR_MAX_DUTY_PCT) {
    integralTerm = candidateInt;
  }
  desiredDuty = constrain(desiredDuty, 0.0f, MOTOR_MAX_DUTY_PCT);

  rampDuty(desiredDuty, dt);
}

bool motorIsRunning() { return running; }
float motorGetTargetRpm() { return targetRpm; }
float motorGetCurrentDutyPct() { return currentDutyPct; }
bool motorHasTachLossFreeze() { return tachLossFrozen; }
