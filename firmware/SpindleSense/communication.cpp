#include "microphone.h"
#include "communication.h"
#include "vibration.h"
#include "config.h"
#include "pins.h"
#include <Arduino.h>
#include <WiFi.h>

#include <esp_timer.h>
#include <esp_random.h>
#include <string.h>
#include <stdlib.h>

static QueueHandle_t qVib = nullptr;
static QueueHandle_t qFeat = nullptr;
static QueueHandle_t qCmd = nullptr;

static volatile bool driveIdle=false;
void commSetDriveIdle(bool idle){driveIdle=idle;}
static uint32_t droppedPackets = 0;
static uint32_t bootSessionId = 0;

// Dedup ring for last 16 command IDs
static uint32_t seenCmdIds[16] = {0};
static uint8_t seenCmdIdx = 0;

// Cached status stats from Core 1
static portMUX_TYPE statMux = portMUX_INITIALIZER_UNLOCKED;
static float stActualHz = 0.0f;
static uint32_t stDroppedSamples = 0;
static bool stMpuOk = false, stRpmOk = false, stCurrOk = false, stMotorRun = false;
static float stTargetRpm = 0.0f;

static uint32_t lastWifiAttemptMs = 0;
static uint32_t lastStatusMs = 0;

static bool isDuplicateCmd(uint32_t id) {
  if (id == 0) return false;
  for (int i = 0; i < 16; ++i) {
    if (seenCmdIds[i] == id) return true;
  }
  seenCmdIds[seenCmdIdx] = id;
  seenCmdIdx = (seenCmdIdx + 1) & 15;
  return false;
}

static bool extractJsonString(const char *json, const char *key, char *out, size_t outMax) {
  char pat[32];
  snprintf(pat, sizeof(pat), "\"%s\"", key);
  const char *p = strstr(json, pat);
  if (!p) return false;
  p = strchr(p + strlen(pat), ':');
  if (!p) return false;
  while (*p && (*p == ':' || *p == ' ' || *p == '\t')) p++;
  if (*p != '\"') return false;
  p++;
  size_t i = 0;
  while (*p && *p != '\"' && i + 1 < outMax) {
    out[i++] = *p++;
  }
  out[i] = '\0';
  return true;
}

static bool extractJsonNumber(const char *json, const char *key, double *out) {
  char pat[32];
  snprintf(pat, sizeof(pat), "\"%s\"", key);
  const char *p = strstr(json, pat);
  if (!p) return false;
  p = strchr(p + strlen(pat), ':');
  if (!p) return false;
  p++;
  while (*p == ' ' || *p == '\t') p++;
  char *endPtr = nullptr;
  double v = strtod(p, &endPtr);
  if (endPtr == p) return false;
  *out = v;
  return true;
}

static DiagState parseStateName(const char *s) {
  if (strcasecmp(s, "GO") == 0) return DiagState::GO;
  if (strcasecmp(s, "CHECK") == 0) return DiagState::CHECK;
  if (strcasecmp(s, "STOP") == 0) return DiagState::STOP;
  if (strcasecmp(s, "LEARNING") == 0) return DiagState::LEARNING;
  if (strcasecmp(s, "LINK_LOST") == 0) return DiagState::LINK_LOST;
  return DiagState::LEARNING;
}

static void handleIncomingJsonCmd(const char *json, size_t len) {
  if (len == 0 || len >= 256) return;
  char buf[256];
  memcpy(buf, json, len);
  buf[len] = '\0';

  double idNum = 0;
  uint32_t id = extractJsonNumber(buf, "id", &idNum) ? (uint32_t)idNum : 0;
  if (isDuplicateCmd(id)) return;

  char cmdStr[24] = {0};
  if (!extractJsonString(buf, "cmd", cmdStr, sizeof(cmdStr))) return;

  DeviceCommand dc = {};
  dc.id = id;
  if (strcasecmp(cmdStr, "arm") == 0) dc.type = CmdType::ARM;
  else if (!strcmp(cmdStr,"run_rpm") || !strcmp(cmdStr,"run_pwm")) {
    double target=0;
    const bool pwm=!strcmp(cmdStr,"run_pwm");
    if(!extractJsonNumber(buf,"target",&target) || !isfinite(target) || floor(target)!=target ||
       (pwm ? target<1 || target>MOTOR_MAX_DUTY_PCT : target<750 || target>3300)) {
      commSendAck(id,"run",false,"Invalid target");
      return;
    }
    dc.type=pwm ? CmdType::RUN_PWM : CmdType::RUN_RPM;
    if(pwm)dc.duty=target;else dc.rpm=target;
  }
  else if (strcasecmp(cmdStr, "keepalive") == 0) dc.type = CmdType::KEEPALIVE;
  else if (strcasecmp(cmdStr, "start") == 0) dc.type = CmdType::START;
  else if (strcasecmp(cmdStr, "stop") == 0) {
    char why[24] = {};
    dc.type = extractJsonString(buf,"reason",why,sizeof(why)) && !strcmp(why,"browser")
              ? CmdType::CLIENT_LOST : CmdType::STOP;
  }
  else if (strcasecmp(cmdStr, "start_pwm") == 0) dc.type = CmdType::START_PWM;
  else if (strcasecmp(cmdStr, "set_pwm") == 0) {
    double duty = 0;
    if (!extractJsonNumber(buf, "duty", &duty) || !(duty >= 1 && duty <= MOTOR_MAX_DUTY_PCT)) return;
    dc.type = CmdType::SET_PWM;
    dc.duty = (float)duty;
  }
  else if (strcasecmp(cmdStr, "set_rpm") == 0) {
    dc.type = CmdType::SET_RPM;
    double r = 0;
    if (extractJsonNumber(buf, "rpm", &r)) dc.rpm = (float)r;
  } else if (strcasecmp(cmdStr, "set_state") == 0) {
    dc.type = CmdType::SET_STATE;
    char st[24] = {0};
    if (extractJsonString(buf, "state", st, sizeof(st))) dc.state = parseStateName(st);
  } else if (strcasecmp(cmdStr, "ping") == 0) dc.type = CmdType::PING;
  else if (strcasecmp(cmdStr, "buzzer_test") == 0) dc.type = CmdType::BUZZER_TEST;
  else return;

  if (qCmd) {
    xQueueSend(qCmd, &dc, 0);
  }
}

#include "direct_link.h"

void commInit(QueueHandle_t vibQ, QueueHandle_t featQ, QueueHandle_t cmdQ) {
  qVib = vibQ;
  qFeat = featQ;
  qCmd = cmdQ;
  bootSessionId = esp_random();

  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  lastWifiAttemptMs = millis();

  ackQueue=xQueueCreate(8,sizeof(Ack));
  configASSERT(ackQueue);
}

void commSendAck(uint32_t cmdId, const char *cmdName, bool ok, const char *msg) {
  Ack ack = {};
  auto &buf=ack.text;
  int n = snprintf(buf, sizeof(buf),
                   "{\"id\":%lu,\"cmd\":\"%s\",\"ok\":%s,\"msg\":\"%s\"}",
                   (unsigned long)cmdId, cmdName, ok ? "true" : "false", msg);
  if (n <= 0) return;
  if(linkUp && n<(int)sizeof(buf))xQueueSend(ackQueue,&ack,0);
}

void commUpdateTelemetryStats(float actualHz, uint32_t droppedSamples, bool mpuOk, bool rpmOk, bool currOk, bool motorRun, float targetRpm) {
  portENTER_CRITICAL(&statMux);
  stActualHz = actualHz;
  stDroppedSamples = droppedSamples;
  stMpuOk = mpuOk;
  stRpmOk = rpmOk;
  stCurrOk = currOk;
  stMotorRun = motorRun;
  stTargetRpm = targetRpm;
  portEXIT_CRITICAL(&statMux);
}

void commTaskLoop() {
  uint32_t now = millis();
  if (WiFi.status() != WL_CONNECTED && (now - lastWifiAttemptMs >= 15000)) {
    lastWifiAttemptMs = now;
    WiFi.reconnect();
  }

  serviceLink();
  Ack ack;
  while(linkUp && !pending && xQueueReceive(ackQueue,&ack,0)==pdTRUE)
    transmit(PKT_TYPE_ACK,ack.text,strlen(ack.text));

  now=millis();
  if (!pending && now - lastStatusMs >= 1000) {
    lastStatusMs = now;
    float hz; uint32_t ds; bool mOk, rOk, cOk, mRun; float tRpm;
    portENTER_CRITICAL(&statMux);
    hz = stActualHz; ds = stDroppedSamples;
    mOk = stMpuOk; rOk = stRpmOk; cOk = stCurrOk; mRun = stMotorRun; tRpm = stTargetRpm;
    portEXIT_CRITICAL(&statMux);

    char sbuf[768], level[16]="null";
    const char* micDiag;
    int bands[8];
    char spectrum[56]="null";
    float db=microphoneLevel(micDiag,bands);
    if(isfinite(db))snprintf(spectrum,sizeof(spectrum),"[%d,%d,%d,%d,%d,%d,%d,%d]",
        bands[0],bands[1],bands[2],bands[3],bands[4],bands[5],bands[6],bands[7]);
    if(isfinite(db))snprintf(level,sizeof(level),"%.1f",db);
    int n = snprintf(
      sbuf, sizeof(sbuf),
      "{\"device_id\":\"%s\",\"session_id\":%lu,\"online\":true,\"uptime_s\":%lu,"
      "\"fw\":\"%s\",\"sample_hz\":%.1f,\"accel_range_g\":%d,\"samples_per_pkt\":%d,"
      "\"dropped_samples\":%lu,\"dropped_packets\":%lu,\"tx_retries\":%lu,\"last_close\":\"%s\","
      "\"mpu_ok\":%s,\"mpu_diag\":\"%s\",\"rpm_ok\":%s,\"curr_ok\":%s,\"mic_ok\":%s,\"mic_dbfs\":%s,\"mic_diag\":\"%s\",\"mic_bands\":%s,"
      "\"wifi_rssi\":%d,\"free_heap\":%lu,\"one_click\":true,\"buzzer_test\":true,\"tcp_ok\":%s,\"motor_running\":%s,\"target_rpm\":%.1f}",
      DEVICE_ID, (unsigned long)bootSessionId, (unsigned long)(now / 1000),
      FIRMWARE_VERSION, hz, VIB_ACCEL_RANGE_G, VIB_SAMPLES_PER_PACKET,
      (unsigned long)ds, (unsigned long)droppedPackets, (unsigned long)stalls, lastClose,
      mOk ? "true" : "false", vibrationDiagnostic(), rOk ? "true" : "false", cOk ? "true" : "false",
      isfinite(db)?"true":"false",level,micDiag,spectrum,
      (WiFi.status() == WL_CONNECTED) ? WiFi.RSSI() : -127,
      (unsigned long)ESP.getFreeHeap(),
      linkUp ? "true" : "false",
      mRun ? "true" : "false", tRpm
    );
    if (n > 0 && (size_t)n < sizeof(sbuf)) {
      transmit(PKT_TYPE_STATUS,sbuf,n);
#if !USB_BINARY_MODE
      // Do not block TCP on an unopened USB CDC endpoint.
      if (Serial && Serial.availableForWrite() >= n + 2) Serial.println(sbuf);
#endif
    }
  }

  // Keep only the newest unsent measurements during backpressure. Never
  // discard bytes of a frame already started, or dequeue an unsent ACK.
  FeatureSnapshot fp;
  while(uxQueueMessagesWaiting(qFeat)>1)xQueueReceive(qFeat,&fp,0);
  if(linkUp && !pending && xQueueReceive(qFeat,&fp,0)==pdTRUE){
    char jbuf[768];
    int n = snprintf(
      jbuf, sizeof(jbuf),
      "{\"timestamp_us\":%llu,\"sequence\":%lu,\"rpm\":%.1f,\"target_rpm\":%.1f,"
      "\"current_avg_a\":%.3f,\"current_peak_a\":%.3f,"
      "\"stop_id\":%lu,\"stop_reason\":\"%s\",\"stop_ms\":%lu,\"stop_heartbeat_ms\":%lu,"
      "\"stop_rpm\":%.1f,\"stop_pwm\":%.1f,\"session_id\":%lu,"
      "\"motor_armed\":%s,\"current_mv\":%lu,\"tach_pulses\":%lu,\"tape_active\":%s,"
      "\"target_duty\":%.1f,\"driver_ready\":%s,"
      "\"motor_duty\":%.1f,\"motor_running\":%s,\"rpm_valid\":%s,\"current_valid\":%s}",
      (unsigned long long)fp.timestamp_us, (unsigned long)fp.sequence,
      fp.rpm, fp.target_rpm, fp.current_avg_a, fp.current_peak_a,
      (unsigned long)fp.stop_id, fp.stop_reason, (unsigned long)fp.stop_ms,
      (unsigned long)fp.stop_heartbeat_ms, fp.stop_rpm, fp.stop_pwm, (unsigned long)bootSessionId,
      fp.motor_armed ? "true" : "false", (unsigned long)fp.current_mv, (unsigned long)fp.tach_pulses, digitalRead(PIN_IR)==LOW?"true":"false",
      fp.target_duty, fp.driver_ready ? "true" : "false",
      fp.motor_duty,
      fp.motor_running ? "true" : "false",
      fp.rpm_valid ? "true" : "false",
      fp.current_valid ? "true" : "false"
    );
    if (n > 0 && (size_t)n < sizeof(jbuf)) {
      transmit(PKT_TYPE_FEAT,jbuf,n);
    }
  }

  VibPacket vp;
  while(uxQueueMessagesWaiting(qVib)>1){
    xQueueReceive(qVib,&vp,0);
    droppedPackets++;
  }
  if(linkUp && !pending && xQueueReceive(qVib,&vp,0)==pdTRUE){
    if(!transmit(PKT_TYPE_VIB,&vp,sizeof(vp)))droppedPackets++;
  }
}

bool commIsWifiConnected() { return WiFi.status() == WL_CONNECTED; }
bool commIsTcpConnected() { return linkUp; }
int commGetWifiRssi() { return (WiFi.status() == WL_CONNECTED) ? WiFi.RSSI() : -127; }
uint32_t commGetDroppedPackets() { return droppedPackets; }
