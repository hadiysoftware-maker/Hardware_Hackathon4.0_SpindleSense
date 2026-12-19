#pragma once
#include <stdint.h>
#include <stddef.h>
#include "config.h"

#define PROTO_VERSION           1
#define PKT_TYPE_VIB            0x01
#define PKT_TYPE_FEAT           0x02
#define PKT_TYPE_STATUS         0x03
#define PKT_TYPE_CMD            0x04
#define PKT_TYPE_ACK            0x05

// Little-endian 16-byte header matching Python struct "<BBIQH"
typedef struct __attribute__((packed)) {
  uint8_t  packet_type;
  uint8_t  protocol_version;
  uint32_t sequence;
  uint64_t start_timestamp_us;
  uint16_t sample_count;
} VibPacketHeader;

typedef struct __attribute__((packed)) {
  int16_t x;
  int16_t y;
  int16_t z;
} VibSample;

typedef struct __attribute__((packed)) {
  VibPacketHeader header;
  VibSample samples[VIB_SAMPLES_PER_PACKET];
} VibPacket;

static_assert(sizeof(VibPacketHeader) == 16, "VibPacketHeader must be 16 bytes");
static_assert(sizeof(VibPacket) == 16 + VIB_SAMPLES_PER_PACKET * 6, "VibPacket size mismatch");

typedef struct {
  uint64_t timestamp_us;
  uint32_t sequence;
  float    rpm;
  float    target_rpm;
  uint32_t current_mv;
  uint32_t tach_pulses;
  bool     motor_armed;
  float    current_avg_a;
  float    current_peak_a;
  const char *stop_reason;
  uint32_t stop_id;
  uint32_t stop_ms;
  uint32_t stop_heartbeat_ms;
  float stop_rpm;
  float stop_pwm;
  float    motor_duty;
  float    target_duty;
  bool     driver_ready;
  bool     motor_running;
  bool     rpm_valid;
  bool     current_valid;
} FeatureSnapshot;

enum class DiagState : uint8_t {
  BOOT = 0,
  GO,
  CHECK,
  STOP,
  LEARNING,
  LINK_LOST
};

enum class CmdType : uint8_t {
  NONE = 0,
  ARM,
  KEEPALIVE,
  START,
  STOP,
  CLIENT_LOST,
  SET_RPM,
  SET_PWM,
  START_PWM,
  RUN_RPM,
  RUN_PWM,
  SET_STATE,
  PING,
  BUZZER_TEST,
};

typedef struct {
  uint32_t  id;
  CmdType   type;
  float     rpm;
  float     duty;
  DiagState state;
} DeviceCommand;

// Standard IEEE 802.3 CRC-32
inline uint32_t crc32_compute(const uint8_t *data, size_t len) {
  uint32_t crc = 0xFFFFFFFFu;
  for (size_t i = 0; i < len; ++i) {
    crc ^= data[i];
    for (int b = 0; b < 8; ++b) {
      crc = (crc & 1u) ? ((crc >> 1) ^ 0xEDB88320u) : (crc >> 1);
    }
  }
  return ~crc;
}

// COBS encode: returns encoded length (caller adds trailing 0x00 delimiter)
inline size_t cobs_encode(const uint8_t *in, size_t len, uint8_t *out) {
  size_t read_idx = 0, write_idx = 1, code_idx = 0;
  uint8_t code = 1;
  while (read_idx < len) {
    if (in[read_idx] == 0) {
      out[code_idx] = code;
      code = 1;
      code_idx = write_idx++;
      read_idx++;
    } else {
      out[write_idx++] = in[read_idx++];
      code++;
      if (code == 0xFF) {
        out[code_idx] = code;
        code = 1;
        code_idx = write_idx++;
      }
    }
  }
  out[code_idx] = code;
  return write_idx;
}

// COBS decode: returns decoded length, or 0 on malformed frame
inline size_t cobs_decode(const uint8_t *in, size_t len, uint8_t *out) {
  size_t read_idx = 0, write_idx = 0;
  while (read_idx < len) {
    uint8_t code = in[read_idx];
    if (code == 0 || read_idx + code > len + 1) return 0;
    read_idx++;
    for (uint8_t i = 1; i < code; ++i) {
      if (read_idx >= len) return 0;
      out[write_idx++] = in[read_idx++];
    }
    if (code < 0xFF && read_idx < len) {
      out[write_idx++] = 0;
    }
  }
  return write_idx;
}
