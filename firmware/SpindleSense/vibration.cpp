#include <Arduino.h>
#include "vibration.h"
#include "pins.h"
#include "config.h"
#include <Wire.h>
#include <esp_timer.h>

static uint8_t mpuAddr = 0;
static bool mpuHealthy = false;
static uint32_t droppedSamples = 0;
static float measuredHz = 0.0f;

static VibPacket activePkt;
static uint16_t sampleIdx = 0;
static uint32_t seqNum = 0;
static uint64_t rateWindowStartUs = 0;
static uint32_t rateWindowSamples = 0;
static uint32_t lastRecoveryAttemptMs = 0;

static bool i2cReadBytes(uint8_t reg, uint8_t *out, size_t n) {
  Wire.beginTransmission(mpuAddr);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom(mpuAddr, (uint8_t)n) != n) return false;
  return Wire.readBytes(out, n) == n;
}

static bool i2cWriteReg(uint8_t reg, uint8_t val) {
  Wire.beginTransmission(mpuAddr);
  Wire.write(reg);
  Wire.write(val);
  return Wire.endTransmission() == 0;
}

static bool resetFifo() {
  if (!i2cWriteReg(0x23, 0x00)) return false;
  if (!i2cWriteReg(0x6A, 0x00)) return false;
  if (!i2cWriteReg(0x6A, 0x04)) return false;
  delay(2);
  if (!i2cWriteReg(0x6A, 0x40)) return false;
  if (!i2cWriteReg(0x23, 0x08)) return false;
  return true;
}

static const char *volatile diagnostic = "boot";
static uint32_t lastPacketMs;
static bool packetSeen=false;
bool vibrationHasRecentPacket(){
  return mpuHealthy && packetSeen && millis()-lastPacketMs<250;
}

// Retry a transient register failure once. Never retry a FIFO data read
// directly, because a short transfer may already have consumed some axes.
static bool readRegister(uint8_t reg,uint8_t *out,size_t size){
  if(i2cReadBytes(reg,out,size))return true;
  delayMicroseconds(150);
  return i2cReadBytes(reg,out,size);
}
static bool busStarted;
static uint32_t clockHz = I2C_CLOCK_HZ;
const char *vibrationDiagnostic() { return diagnostic; }

static bool failMpu(const char *reason) {
  diagnostic = reason;
  measuredHz = 0;
  mpuHealthy = false;
  sampleIdx = 0;
  lastRecoveryAttemptMs = millis();
  return false;
}

bool vibrationInit() {
#if !ENABLE_MPU6050
  return failMpu("disabled");
#endif
  if (busStarted) {
    Wire.end();
    busStarted = false;
    clockHz = 200000; // Leave bandwidth for 6 kB/s FIFO plus register reads.
  }
  pinMode(PIN_MPU_SDA, INPUT_PULLUP);
  pinMode(PIN_MPU_SCL, INPUT_PULLUP);
  delayMicroseconds(50);
  if (!digitalRead(PIN_MPU_SCL)) return failMpu("SCL low");
  if (!digitalRead(PIN_MPU_SDA)) {
    // Release a slave interrupted mid-byte, then generate STOP.
    pinMode(PIN_MPU_SCL, OUTPUT_OPEN_DRAIN);
    for (int i=0; i<9; ++i) {
      digitalWrite(PIN_MPU_SCL, LOW); delayMicroseconds(10);
      digitalWrite(PIN_MPU_SCL, HIGH); delayMicroseconds(10);
      if (digitalRead(PIN_MPU_SDA)) break;
    }
    digitalWrite(PIN_MPU_SCL, LOW);
    pinMode(PIN_MPU_SDA, OUTPUT_OPEN_DRAIN);
    digitalWrite(PIN_MPU_SDA, LOW); delayMicroseconds(10);
    digitalWrite(PIN_MPU_SCL, HIGH); delayMicroseconds(10);
    digitalWrite(PIN_MPU_SDA, HIGH); delayMicroseconds(10);
    if (!digitalRead(PIN_MPU_SDA)) return failMpu("SDA low");
  }
  busStarted = Wire.begin(PIN_MPU_SDA, PIN_MPU_SCL, 100000);
  if (!busStarted) return failMpu("bus init");
  Wire.setTimeOut(15);
  const char *reason = "no ACK 0x68/0x69";
  for (mpuAddr=0x68; mpuAddr<=0x69; ++mpuAddr) {
    Wire.beginTransmission(mpuAddr);
    if (Wire.endTransmission()!=0) continue;
    uint8_t who=0;
    if (!i2cReadBytes(0x75,&who,1)) { reason="ID read"; continue; }
    if (who==0x68) break;
    reason="unexpected ID";
    if (Serial) Serial.printf("MPU 0x%02x ID 0x%02x\n",mpuAddr,who);
  }
  if (mpuAddr>0x69) return failMpu(reason);

  if (!i2cWriteReg(0x6B, 0x80)) return failMpu("configuration");
  delay(100);
  if (!i2cWriteReg(0x6B, 0x01)) return failMpu("configuration"); // PLL X gyro
  delay(20);
  if (!i2cWriteReg(0x1A, 0x01)) return failMpu("configuration"); // 184Hz accel DLPF
  if (!i2cWriteReg(0x19, 0x00)) return failMpu("configuration"); // 1kHz
  if (!i2cWriteReg(0x1C, 0x08)) return failMpu("configuration"); // +/-4g (8192 LSB/g)
  if (!i2cWriteReg(0x38, 0x10)) return failMpu("configuration"); // FIFO overflow flag
  if (!resetFifo()) return failMpu("configuration");

  sampleIdx = 0;
  if (!Wire.setClock(clockHz)) return failMpu("clock");
  lastPacketMs = millis();
  packetSeen=false;
  diagnostic = "waiting FIFO";
  rateWindowStartUs = (uint64_t)esp_timer_get_time();
  rateWindowSamples = 0;
  mpuHealthy = true;
  return true;
}

void vibrationPoll(VibPacket *outPacket, bool *packetReady) {
  *packetReady = false;
  if (!mpuHealthy) {
    uint32_t nowMs = millis();
    if (nowMs - lastRecoveryAttemptMs >= 1000) {
      lastRecoveryAttemptMs = nowMs;
      vibrationInit();
    }
    return;
  }

  if (millis()-lastPacketMs > 350) {
    failMpu("FIFO stalled");
    return;
  }
  // Batch FIFO traffic while still polling the motor task every iteration.
  static uint32_t polled=0;
  if(millis()-polled<5)return;
  polled=millis();
  uint8_t intStatus = 0;
  if (!readRegister(0x3A, &intStatus, 1)) {
    failMpu("status read");
    return;
  }
  if (intStatus & 0x10) {
    droppedSamples += 170;
    sampleIdx = 0;
    if (!resetFifo()) failMpu("FIFO reset");
    return;
  }

  uint8_t cntBuf[2];
  if (!readRegister(0x72, cntBuf, 2)) {
    failMpu("count read");
    return;
  }
  int bytes = ((int)cntBuf[0] << 8) | cntBuf[1];
  if (bytes >= 1024) {
    droppedSamples += 170;
    sampleIdx = 0;
    if (!resetFifo()) failMpu("FIFO reset");
    return;
  }

  uint8_t burst[96];
  while (bytes >= 6) {
    int n = bytes / 6;
    if (n > 16) n = 16;
    if (!i2cReadBytes(0x74, burst, (size_t)n * 6)) {
      uint8_t who=0,range=0,power=0;
      droppedSamples+=sampleIdx+bytes/6;
      sampleIdx=0;
      ++seqNum; // invalidate the analysis window across the lost block
      if(!readRegister(0x75,&who,1) || who!=0x68 ||
         !readRegister(0x1C,&range,1) || range!=0x08 ||
         !readRegister(0x6B,&power,1) || power!=0x01 || !resetFifo()){
        failMpu("FIFO read");
      }else{
        diagnostic="FIFO resync";
        packetSeen=false;
      }
      // Do not advance lastPacketMs. Repeated failures trip the existing watchdog.
      return;
    }

    uint64_t nowUs = (uint64_t)esp_timer_get_time();
    for (int i = 0; i < n; ++i) {
      if (sampleIdx == 0) {
        activePkt.header.packet_type = PKT_TYPE_VIB;
        activePkt.header.protocol_version = PROTO_VERSION;
        activePkt.header.sequence = seqNum;
        activePkt.header.start_timestamp_us = nowUs;
        activePkt.header.sample_count = VIB_SAMPLES_PER_PACKET;
      }
      int base = i * 6;
      activePkt.samples[sampleIdx].x = (int16_t)((burst[base] << 8) | burst[base + 1]);
      activePkt.samples[sampleIdx].y = (int16_t)((burst[base + 2] << 8) | burst[base + 3]);
      activePkt.samples[sampleIdx].z = (int16_t)((burst[base + 4] << 8) | burst[base + 5]);
      sampleIdx++;
      rateWindowSamples++;

      if (sampleIdx >= VIB_SAMPLES_PER_PACKET) {
        *outPacket = activePkt;
        *packetReady = true;
        packetSeen=true;
        lastPacketMs = millis();
        diagnostic = clockHz==200000 ? "OK 200k" : "OK 400k";
        seqNum++;
        sampleIdx = 0;
      }
    }
    bytes -= n * 6;
  }

  uint64_t nowUs = (uint64_t)esp_timer_get_time();
  if (nowUs - rateWindowStartUs >= 1000000ULL) {
    measuredHz = (float)rateWindowSamples * 1e6f / (float)(nowUs - rateWindowStartUs);
    rateWindowSamples = 0;
    rateWindowStartUs = nowUs;
  }
}

bool vibrationIsHealthy() { return mpuHealthy; }
float vibrationActualHz() { return measuredHz; }
uint32_t vibrationDroppedSamples() { return droppedSamples; }
