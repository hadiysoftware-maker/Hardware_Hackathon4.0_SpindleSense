#include <Arduino.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <freertos/queue.h>
#include <esp_timer.h>

#include "pins.h"
#include "config.h"
#include "protocol.h"
#include "vibration.h"
#include "rpm.h"
#include "current.h"
#include "motor.h"
#include "indicators.h"
#include "microphone.h"
#include "communication.h"

static QueueHandle_t vibQueue = nullptr;
static QueueHandle_t featQueue = nullptr;
static QueueHandle_t cmdQueue = nullptr;

// Motor outputs default off. Arming and starting are separate operator actions.
static bool armed = false;
static uint32_t armedAt = 0, lastHeartbeat = 0;
static const char *stopReason = "boot";
static uint32_t stopId = 0, stopMs = 0, stopHeartbeatMs = 0;
static float stopRpm = 0, stopDuty = 0;
static const char *inputFault() {
  if (!ENABLE_MOTOR || !motorDriverReady()) return "driver";
  if (!commIsTcpConnected()) return "tcp";
  if (!vibrationIsHealthy()) return "accelerometer";
  if (!rpmIsValid()) return "tach_invalid";
  if (!currentIsValid()) return "current";
  // SET_STATE STOP disarms synchronously. A latched LED/buzzer is not a
  // sensor fault and must not veto a later validated, explicit Start.
  if (armed && indicatorsGetState() == DiagState::STOP) return "diagnostic";
  return nullptr;
}
static bool inputsReady() { return inputFault() == nullptr; }
static void disarm(const char *reason, float previousDuty) {
  bool wasActive = armed || motorIsRunning();
  armed = false;
  motorStopImmediate();
  if (!wasActive) return; // An additional stop must not erase the original trip.
  stopReason = reason;
  ++stopId;
  stopMs = millis();
  stopHeartbeatMs = stopMs - lastHeartbeat;
  stopRpm = rpmGetSmoothed();
  stopDuty = previousDuty;
}
static void processCommand(const DeviceCommand &cmd) {
  switch (cmd.type) {
    case CmdType::RUN_RPM:
    case CmdType::RUN_PWM: {
      const bool pwm=cmd.type==CmdType::RUN_PWM;
      const bool valid=pwm ? cmd.duty>=1 && cmd.duty<=MOTOR_MAX_DUTY_PCT :
                             cmd.rpm>=750 && cmd.rpm<=3300;
      if(!valid || armed || motorIsRunning() || motorGetCurrentDutyPct()!=0 ||
         rpmGetSmoothed()!=0 || !inputsReady() || !vibrationHasRecentPacket()) {
        commSendAck(cmd.id,"run",false,"Start blocked. Check sensors, drive and shaft");
        break;
      }
      // Arm, set and start in the same control task. No deferred start or retry.
      indicatorsSetState(DiagState::GO);
      armed=true;
      armedAt=lastHeartbeat=millis();
      if(pwm)motorSetTargetDuty(cmd.duty);else motorSetTargetRpm(cmd.rpm);
      if(!inputsReady() || (pwm ? motorGetTargetDuty()!=cmd.duty || motorGetTargetRpm()!=0 :
                                 motorGetTargetRpm()!=cmd.rpm || motorGetTargetDuty()!=0)){
        disarm("driver",0);
        commSendAck(cmd.id,"run",false,"Target not accepted");
        break;
      }
      indicatorsSetState(DiagState::GO);
      motorStart();
      if(!motorIsRunning())disarm("driver",0);
      commSendAck(cmd.id,"run",motorIsRunning(),motorIsRunning()?"Drive started":"Driver unavailable");
      break;
    }
    case CmdType::ARM:
      if (!inputsReady() || motorIsRunning() || rpmGetSmoothed() > 0) {
        commSendAck(cmd.id, "arm", false, "Check sensors and stopped shaft");
        break;
      }
      indicatorsSetState(DiagState::GO);
      armed = true;
      armedAt = lastHeartbeat = millis();
      motorSetTargetRpm(0);
      commSendAck(cmd.id, "arm", true, "Apply RPM or PWM then start within 30 s");
      break;
    case CmdType::KEEPALIVE:
      if (armed) lastHeartbeat = millis();
      break;
    case CmdType::START_PWM:
    case CmdType::START:
      if (!armed || !inputsReady() || motorIsRunning() || rpmGetSmoothed() > 0 ||
          millis()-armedAt >= 30000 || millis()-lastHeartbeat >= 2000 ||
          (cmd.type == CmdType::START_PWM ? motorGetTargetDuty() < 1 : motorGetTargetRpm() < 750)) {
        commSendAck(cmd.id, "start", false, "Arm and apply the selected target first");
        break;
      }
      indicatorsSetState(DiagState::GO);
      motorStart();
      if (!motorIsRunning()) disarm("driver", 0);
      commSendAck(cmd.id, "start", motorIsRunning(), motorIsRunning() ? "Drive started" : "Driver unavailable");
      break;
    case CmdType::STOP:
    case CmdType::CLIENT_LOST:
      disarm(cmd.type == CmdType::CLIENT_LOST ? "browser" : "operator", motorGetCurrentDutyPct());
      commSendAck(cmd.id, "stop", true, "Drive disabled");
      break;
    case CmdType::SET_PWM:
      if (armed && inputsReady() && (!motorIsRunning() || motorGetTargetDuty() > 0)
          && cmd.duty >= 1 && cmd.duty <= MOTOR_MAX_DUTY_PCT) {
        motorSetTargetDuty(cmd.duty);
        commSendAck(cmd.id, "set_pwm", true, "Duty target updated");
      } else commSendAck(cmd.id, "set_pwm", false, "Check arm, mode and duty");
      break;
    case CmdType::SET_RPM:
      if (armed && inputsReady() && (!motorIsRunning() || motorGetTargetDuty() == 0) && cmd.rpm >= 750 && cmd.rpm <= 3300) {
        motorSetTargetRpm(cmd.rpm);
        commSendAck(cmd.id, "set_rpm", true, "Target updated");
      } else commSendAck(cmd.id, "set_rpm", false, "Arm first, range 750-3300");
      break;
    case CmdType::SET_STATE:
      if (cmd.state == DiagState::STOP) disarm("diagnostic", motorGetCurrentDutyPct());
      indicatorsSetState(cmd.state);
      commSendAck(cmd.id, "set_state", true, "state updated");
      break;
    case CmdType::BUZZER_TEST: {
      bool ok=!armed && !motorIsRunning() && rpmGetSmoothed()==0 && inputsReady() && buzzerTest();
      commSendAck(cmd.id,"buzzer_test",ok,ok?"6 s beep sequence started":"Blocked: check idle state, alarms or cooldown");
      break;
    }
    case CmdType::PING:
      commSendAck(cmd.id, "ping", true, "pong");
      break;
    default:
      break;
  }
}

// Core 1: Deterministic sensor acquisition, motor control, and indicators
static void acqTask(void *arg) {
  (void)arg;
  uint32_t lastFeatMs = millis();
  uint32_t featSeq = 0;

  for (;;) {
    DeviceCommand cmd;
    for (int i=0; i<CMD_QUEUE_LEN && xQueueReceive(cmdQueue, &cmd, 0) == pdTRUE; ++i) {
      processCommand(cmd);
    }

    VibPacket vp;
    bool pktReady = false;
    vibrationPoll(&vp, &pktReady);
    if (pktReady) {
      xQueueSend(vibQueue, &vp, 0); // Non-blocking: never wait for Wi-Fi/TCP
    }

    rpmUpdate(motorIsRunning() && motorGetCurrentDutyPct() > 0);
    currentSample();
    const bool wasRunning = motorIsRunning();
    const float priorDuty = motorGetCurrentDutyPct();
    if (armed) {
      const char *fault = inputFault();
      if (fault) disarm(fault,priorDuty);
      else if (millis()-lastHeartbeat >= 2000) disarm("heartbeat",priorDuty);
      else if (!wasRunning && millis()-armedAt >= 30000) disarm("arm_expired",priorDuty);
    }
    motorUpdate(rpmGetSmoothed(), rpmIsValid());
    if (armed && wasRunning && !motorIsRunning()) {
      disarm(!motorDriverReady() ? "driver" : !rpmIsValid() || !isfinite(rpmGetSmoothed()) ?
             "tach_invalid" : rpmGetSmoothed() > MOTOR_MAX_RPM ? "overspeed" : "tach_loss", priorDuty);
    }
    commSetDriveIdle(!armed && !motorIsRunning() && motorGetCurrentDutyPct()==0 && rpmGetSmoothed()==0);
    indicatorsUpdate(motorIsRunning(), inputFault()!=nullptr);

    uint32_t nowMs = millis();
    if (nowMs - lastFeatMs >= 100) {
      lastFeatMs = nowMs;
      FeatureSnapshot fp = {};
      fp.timestamp_us = (uint64_t)esp_timer_get_time();
      fp.sequence = featSeq++;
      fp.rpm = rpmGetSmoothed();
      fp.target_rpm = motorGetTargetRpm();
      fp.motor_armed = armed;
      fp.current_mv = currentMillivolts();
      fp.tach_pulses = rpmGetPulseCount();
      fp.current_avg_a = currentGetAvgA();
      fp.current_peak_a = currentGetPeakAndResetA();
      fp.stop_id = stopId;
      fp.stop_reason = stopReason;
      fp.stop_ms = stopMs;
      fp.stop_heartbeat_ms = stopHeartbeatMs;
      fp.stop_rpm = stopRpm;
      fp.stop_pwm = stopDuty;
      fp.target_duty = motorGetTargetDuty();
      fp.driver_ready = motorDriverReady();
      fp.motor_duty = motorGetCurrentDutyPct();
      fp.motor_running = motorIsRunning();
      fp.rpm_valid = rpmIsValid();
      fp.current_valid = currentIsValid();

      xQueueSend(featQueue, &fp, 0);

      commUpdateTelemetryStats(
        vibrationActualHz(),
        vibrationDroppedSamples(),
        vibrationIsHealthy(),
        rpmIsValid(),
        currentIsValid(),
        motorIsRunning(),
        motorGetTargetRpm()
      );
    }

    vTaskDelay(pdMS_TO_TICKS(2));
  }
}

// Core 0: Wi-Fi, TCP, USB COBS transport, and 1 Hz status reporting
static void commTask(void *arg) {
  (void)arg;
  for (;;) {
    commTaskLoop();
    vTaskDelay(pdMS_TO_TICKS(10));
  }
}

void setup() {
  // 1. Motor MUST be forced OFF before anything else
  motorInit();

  Serial.begin(115200);
  delay(800);
#if !USB_BINARY_MODE
  if (Serial) Serial.printf("SpindleSense v%s booting (ENABLE_MIC=%d)...\n", FIRMWARE_VERSION, ENABLE_MIC);
#endif

  indicatorsInit();
  bool mpuOk = vibrationInit();
  rpmInit();
  currentInit();
  microphoneInit();

#if !USB_BINARY_MODE
  if (Serial) Serial.printf("Init: MPU=%s TACH=%s CURR=%s MIC=I2S\n",
                mpuOk ? "OK" : "FAIL",
                ENABLE_TACH ? "OK" : "OFF",
                currentIsValid() ? "OK" : "CHECK");
#endif

  vibQueue = xQueueCreate(VIB_QUEUE_LEN, sizeof(VibPacket));
  featQueue = xQueueCreate(FEAT_QUEUE_LEN, sizeof(FeatureSnapshot));
  cmdQueue = xQueueCreate(CMD_QUEUE_LEN, sizeof(DeviceCommand));

  commInit(vibQueue, featQueue, cmdQueue);

  xTaskCreatePinnedToCore(acqTask, "acqTask", 8192, nullptr, 4, nullptr, 1);
  xTaskCreatePinnedToCore(commTask, "commTask", 8192, nullptr, 2, nullptr, 0);
}

void loop() {
  vTaskDelay(pdMS_TO_TICKS(1000));
}
