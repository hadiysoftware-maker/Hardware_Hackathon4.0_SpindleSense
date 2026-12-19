#pragma once
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include "protocol.h"

void commInit(QueueHandle_t vibQ, QueueHandle_t featQ, QueueHandle_t cmdQ);
void commTaskLoop();
void commSetDriveIdle(bool idle);
void commSendAck(uint32_t cmdId, const char *cmdName, bool ok, const char *msg);
void commUpdateTelemetryStats(float actualHz, uint32_t droppedSamples, bool mpuOk, bool rpmOk, bool currOk, bool motorRun, float targetRpm);
bool commIsWifiConnected();
bool commIsTcpConnected();
int commGetWifiRssi();
uint32_t commGetDroppedPackets();
