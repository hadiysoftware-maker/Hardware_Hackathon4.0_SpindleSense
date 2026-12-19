#pragma once

void motorInit();
void motorStart();
void motorStopImmediate();
void motorSetTargetRpm(float rpm);
void motorUpdate(float measuredRpm, bool rpmValid);

bool motorIsRunning();
float motorGetTargetRpm();
float motorGetCurrentDutyPct();
bool motorHasTachLossFreeze();
bool motorDriverReady();
void motorSetTargetDuty(float pct);
float motorGetTargetDuty();
