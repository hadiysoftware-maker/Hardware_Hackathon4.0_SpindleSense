#pragma once
#include <stdint.h>

void rpmInit();
void rpmUpdate(bool driven);
float rpmGetSmoothed();
bool rpmIsValid();
bool rpmIsFaulted();
uint32_t rpmGetPulseCount();
