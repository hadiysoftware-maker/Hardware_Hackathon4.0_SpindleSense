#pragma once
#include "protocol.h"

void indicatorsInit();
void indicatorsSetState(DiagState state);
DiagState indicatorsGetState();
void indicatorsUpdate(bool running, bool fault);
bool buzzerTest();
