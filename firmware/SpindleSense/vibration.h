#pragma once
#include <stdint.h>
#include "protocol.h"

const char *vibrationDiagnostic();
bool vibrationInit();
void vibrationPoll(VibPacket *outPacket, bool *packetReady);
bool vibrationIsHealthy();
bool vibrationHasRecentPacket();
float vibrationActualHz();
uint32_t vibrationDroppedSamples();
