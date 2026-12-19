#include "current.h"
#include "pins.h"
#include "config.h"
#include <Arduino.h>
#include <math.h>

static constexpr float DIVIDER_RATIO = CURR_R2_OHM / (CURR_R1_OHM + CURR_R2_OHM);
static constexpr float EFFECTIVE_MV_PER_A = CURR_SENS_MV_PER_A * DIVIDER_RATIO;

static float zeroOffsetMv = 1250.0f;
static float avgCurrentA = 0.0f;
static float peakCurrentA = 0.0f;
static bool calValid = false;
static bool readingValid = false;

void currentInit() {
#if !ENABLE_CURRENT
  calValid = false;
  readingValid = false;
  return;
#endif
  analogReadResolution(12);
  analogSetPinAttenuation(PIN_CURRENT, ADC_11db);

  double sum = 0.0;
  for (int i = 0; i < 200; ++i) {
    sum += (double)analogReadMilliVolts(PIN_CURRENT);
    delay(1);
  }
  zeroOffsetMv = (float)(sum / 200.0);
  calValid = (zeroOffsetMv >= 200.0f && zeroOffsetMv <= 3000.0f);
  readingValid = calValid;
  avgCurrentA = 0.0f;
  peakCurrentA = 0.0f;
}

static unsigned int lastMv = 0;
unsigned int currentMillivolts() { return lastMv; }

void currentSample() {
#if !ENABLE_CURRENT
  readingValid = false;
  return;
#endif
  uint32_t mv = analogReadMilliVolts(PIN_CURRENT);
  lastMv = mv;
  readingValid = calValid && (mv >= 100 && mv <= 3250);
  float instA = ((float)mv - zeroOffsetMv) / EFFECTIVE_MV_PER_A;
  avgCurrentA = 0.12f * instA + 0.88f * avgCurrentA;
  if (fabsf(instA) > fabsf(peakCurrentA)) {
    peakCurrentA = instA;
  }
}

float currentGetAvgA() { return avgCurrentA; }

float currentGetPeakAndResetA() {
  float p = peakCurrentA;
  peakCurrentA = 0.0f;
  return p;
}

bool currentIsValid() { return readingValid; }
