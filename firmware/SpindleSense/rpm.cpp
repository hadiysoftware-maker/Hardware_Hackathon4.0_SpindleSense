#include "rpm.h"
#include "pins.h"
#include "tach_filter.h"
#include <Arduino.h>
#include <esp_timer.h>

static portMUX_TYPE tachMux = portMUX_INITIALIZER_UNLOCKED;
static volatile uint64_t pendingEdge = 0;
static volatile bool overrun = false;
static TachFilter tach;
static TapePulse tape;

void IRAM_ATTR onTapeChange() {
  portENTER_CRITICAL_ISR(&tachMux);
  const uint64_t pulse=tape.change(esp_timer_get_time(),digitalRead(PIN_IR)==LOW);
  if(pulse){
    if(pendingEdge)overrun=true;
    pendingEdge=pulse;
  }
  portEXIT_CRITICAL_ISR(&tachMux);
}

void rpmInit() {
#if ENABLE_TACH
  pinMode(PIN_IR, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(PIN_IR), onTapeChange, CHANGE);
#endif
}

void rpmUpdate(bool driven) {
#if ENABLE_TACH
  portENTER_CRITICAL(&tachMux);
  const uint64_t edge = pendingEdge;
  const bool missed = overrun;
  pendingEdge = 0;
  overrun = false;
  portEXIT_CRITICAL(&tachMux);
  tach.update(esp_timer_get_time(), edge, missed, driven);
#endif
}

float rpmGetSmoothed() { return tach.rpm; }
bool rpmIsValid() { return ENABLE_TACH && !tach.fault; }
bool rpmIsFaulted() { return !rpmIsValid(); }
uint32_t rpmGetPulseCount() { return tach.count; }
