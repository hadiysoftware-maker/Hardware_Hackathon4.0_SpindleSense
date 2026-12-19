#pragma once
#include <stdint.h>
#include "config.h"

// Active-low reflective detector. Timestamp the leading edge only once the
// strip has cleared. Ignore sub-150 us spikes, merge brief chatter in a mark.
struct TapePulse {
  uint64_t start=0,lastRise=0;
  bool low=false;
  inline uint64_t change(uint64_t now,bool active) {
    if(active){
      if(!low && (!lastRise || now-lastRise>=150))start=now;
      low=true;
      return 0;
    }
    if(!low)return 0;
    low=false;
    lastRise=now;
    if(!start || now-start<150)return 0;
    uint64_t accepted=start;
    start=0;
    return accepted;
  }
};

// One falling edge per revolution. Keep motion detection independent of
// powered revolutions so switching off never clears a coasting interlock.
struct TachFilter {
  uint64_t last = 0, lastGood = 0, previousPeriod = 0;
  uint32_t count = 0;
  float rpm = 0;
  bool fault = false, wasDriven = false, coasting = false;

  void update(uint64_t now, uint64_t edge, bool overrun, bool driven) {
    if (wasDriven && !driven) coasting = rpm > 0 && !fault;
    if (!wasDriven && driven) {
      count = 0;
      previousPeriod = 0;
      coasting = false;
    }
    wasDriven = driven;
    if (edge && edge != last) {
      const uint64_t dt = edge - last;
      const bool first = !last || dt > TACH_ZERO_TIMEOUT_US;
      last = edge;
      if (overrun || (!driven && !coasting) ||
          (!first && dt < 60000000ULL / (uint64_t)MOTOR_MAX_RPM)) {
        fault = true;
        previousPeriod = 0;
      } else if (!first && !fault) {
        // Require two compatible periods before publishing a speed or count.
        if (previousPeriod && dt*2 >= previousPeriod && dt <= previousPeriod*2) {
          const float instant = 60000000.0f / dt;
          rpm = rpm > 0 ? .25f*instant + .75f*rpm : instant;
          lastGood = edge;
          if (driven) ++count;
        }
        previousPeriod = dt;
      } else previousPeriod = 0;
    }
    if (lastGood && now-lastGood >= TACH_ZERO_TIMEOUT_US) {
      if (driven) fault = true;
      rpm = 0;
      lastGood = 0;
      previousPeriod = 0;
      coasting = false;
    }
    if (!driven && last && now-last >= TACH_ZERO_TIMEOUT_US) {
      last = lastGood = previousPeriod = 0;
      rpm = 0;
      coasting = fault = false;
    }
  }
};
