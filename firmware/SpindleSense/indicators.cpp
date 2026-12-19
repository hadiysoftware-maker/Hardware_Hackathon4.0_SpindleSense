#include "indicators.h"
#include "pins.h"
#include "config.h"
#include <Arduino.h>

static DiagState currentState = DiagState::LEARNING;
static uint32_t alarmStart=0;
static bool muted=false;
static bool alarming(DiagState state){
  return state==DiagState::CHECK || state==DiagState::STOP;
}
static bool testing=false;
static uint32_t testStart=0;
static DiagState shown=DiagState::BOOT;

static void setRgb(uint8_t r, uint8_t g, uint8_t b) {
#if ENABLE_INDICATORS
  ledcWrite(PIN_LED_R, 255 - r);
  ledcWrite(PIN_LED_G, 255 - g);
  ledcWrite(PIN_LED_B, 255 - b);
#endif
}

static void setBuzzer(bool on) {
#if ENABLE_INDICATORS
  digitalWrite(PIN_BUZZER, on ? HIGH : LOW);
#endif
}

void indicatorsInit() {
#if !ENABLE_INDICATORS
  return;
#endif
  pinMode(PIN_BUZZER, OUTPUT);
  setBuzzer(false);

  ledcAttach(PIN_LED_R, 5000, 8);
  ledcAttach(PIN_LED_G, 5000, 8);
  ledcAttach(PIN_LED_B, 5000, 8);

  setRgb(255,0,0);
}

void indicatorsSetState(DiagState state) {
  if(state==currentState && !testing)return;
  // Repeated state updates or CHECK/STOP transitions share one alarm window.
  if(alarming(state) && !alarming(currentState)){
    alarmStart=millis();
    muted=false;
  }
  currentState = state;
  setBuzzer(false);
  testing=false;
}

bool buzzerTest(){
  if(!ENABLE_INDICATORS || testing || currentState==DiagState::STOP ||
     currentState==DiagState::CHECK || (testStart && millis()-testStart<7000))return false;
  testing=true;
  testStart=millis();
  setBuzzer(true);
  return true;
}

static void showLed(DiagState state){
  if(shown==state)return;
  shown=state;
  switch (state) {
    case DiagState::GO:        setRgb(0, 255, 0); break;
    case DiagState::CHECK:     setRgb(255, 255, 0); break;
    case DiagState::STOP:      setRgb(255, 0, 0); break;
    case DiagState::LEARNING:  setRgb(0, 0, 255); break;
    case DiagState::LINK_LOST: setRgb(255, 0, 0); break;
    default:                   setRgb(0, 0, 0); break;
  }
}

DiagState indicatorsGetState() { return currentState; }

void indicatorsUpdate(bool running, bool fault) {
#if !ENABLE_INDICATORS
  return;
#endif
  uint32_t now = millis();
  showLed(fault || !running ? DiagState::STOP : currentState);
  if(testing){
    if(!running && !fault && now-testStart<6000){
      setBuzzer((now-testStart)%500<250);
      return;
    }
    testing=false;
    setBuzzer(false);
  }
  if(alarming(currentState) && !muted){
    const uint32_t elapsed=now-alarmStart;
    if(elapsed>=6000){
      muted=true;
      setBuzzer(false);
    }else{
      setBuzzer(currentState==DiagState::CHECK ? elapsed%2000<150 : elapsed%500<250);
    }
  }
}
