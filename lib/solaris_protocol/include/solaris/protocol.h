// Solaris Net application frame, protocol v1.
//
// This is the payload our nodes put inside a MeshCore PAYLOAD_TYPE_GRP_DATA
// packet. MeshCore takes care of routing, packet-level de-duplication and
// AES encryption; this layer only defines what the bytes mean.
//
// Spec: docs/mesh/protocol-v1.md. The codec has no Arduino or heap
// dependencies, so it builds for the ESP32 and for the native test runner.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace solaris {
namespace proto {

const uint8_t kVersion = 1;
const size_t kHeaderSize = 17;

// MeshCore caps group data at 165 bytes (MAX_GROUP_DATA_LENGTH).
const size_t kMaxFrameSize = 165;

// GRP_DATA data-type used for Solaris frames. FF00-FFFF is MeshCore's
// testing/dev range, see MeshCore docs/number_allocations.md. Request a
// permanent ID before publishing the project.
const uint16_t kMeshCoreDataType = 0xFF53;

// Special destination IDs.
const uint32_t kDestGateway = 0x00000000;
const uint32_t kDestBroadcast = 0xFFFFFFFF;

enum MsgType {
  MSG_SENSOR_DATA = 0x01,
  MSG_DEVICE_STATUS = 0x02,
  MSG_BATTERY_STATUS = 0x03,
  MSG_HEARTBEAT = 0x04,
  MSG_CONFIG_UPDATE = 0x05,
  MSG_COMMAND = 0x06,
  MSG_ACK = 0x07,
  MSG_ERROR = 0x08,
  MSG_NETWORK_STATUS = 0x09,
  MSG_LOCATION = 0x0A,
};

// Header flag bits.
const uint8_t kFlagAckRequested = 0x01;
const uint8_t kFlagHighPriority = 0x02;
const uint8_t kAttemptShift = 2;       // bits 2-3: transmission attempt 0..3
const uint8_t kAttemptMask = 0x0C;

enum SensorKind {
  SENSOR_UNKNOWN = 0,
  SENSOR_TEMPERATURE_C = 1,
  SENSOR_HUMIDITY_PCT = 2,
  SENSOR_PRESSURE_HPA = 3,
  SENSOR_VOLTAGE_V = 4,
  SENSOR_CURRENT_MA = 5,
  SENSOR_LIGHT_LUX = 6,
  SENSOR_GENERIC = 255,
};

const uint8_t kMaxReadings = 24;      // 17 + 1 + 24 * 6 = 162 bytes
const uint8_t kMaxConfigItems = 24;   // 17 + 1 + 24 * 5 = 138 bytes
const uint8_t kMaxCommandArgs = 32;
const uint8_t kMaxErrorDetail = 64;
const uint8_t kBatteryPercentUnknown = 0xFF;

struct Header {
  uint8_t version;
  uint8_t msg_type;
  uint8_t flags;
  uint32_t src_id;
  uint32_t dst_id;
  uint16_t seq;
  uint32_t timestamp;  // unix seconds, 0 = sender has no valid clock
};

struct SensorReading {
  uint8_t sensor_id;
  uint8_t kind;  // SensorKind
  float value;
};

struct SensorData {
  uint8_t count;
  SensorReading readings[kMaxReadings];
};

struct DeviceStatus {
  uint8_t fw_major;
  uint8_t fw_minor;
  uint8_t fw_patch;
  uint16_t status_code;  // 0 = OK, otherwise device-specific fault code
  uint32_t uptime_s;
  uint16_t battery_mv;
};

const uint8_t kBatteryCharging = 0x01;
const uint8_t kBatteryExternalPower = 0x02;

struct BatteryStatus {
  uint16_t battery_mv;
  uint8_t percent;  // 0..100, kBatteryPercentUnknown if not known
  uint8_t flags;    // kBatteryCharging | kBatteryExternalPower
};

struct Heartbeat {
  uint32_t uptime_s;
  uint16_t battery_mv;
};

struct ConfigItem {
  uint8_t key;
  int32_t value;
};

struct ConfigUpdate {
  uint8_t count;
  ConfigItem items[kMaxConfigItems];
};

struct Command {
  uint8_t command_id;
  uint8_t arg_len;
  uint8_t args[kMaxCommandArgs];
};

struct Ack {
  uint16_t acked_seq;
  uint8_t result;  // 0 = accepted
};

struct Error {
  uint16_t error_code;
  uint8_t detail_len;
  char detail[kMaxErrorDetail];  // not NUL-terminated on the wire
};

struct NetworkStatus {
  int16_t last_rssi_dbm;
  int8_t last_snr_q4;  // SNR in dB * 4, like MeshCore
  uint16_t rx_count;
  uint16_t tx_count;
  uint16_t fail_count;
  uint8_t neighbor_count;
};

struct Location {
  int32_t lat_e7;  // degrees * 1e7
  int32_t lon_e7;
  int16_t alt_m;
  uint8_t satellites;
};

struct Frame {
  Header header;
  union {
    SensorData sensor;
    DeviceStatus device;
    BatteryStatus battery;
    Heartbeat heartbeat;
    ConfigUpdate config;
    Command command;
    Ack ack;
    Error error;
    NetworkStatus network;
    Location location;
  } body;
};

enum Result {
  OK = 0,
  ERR_BUFFER_TOO_SMALL = -1,
  ERR_TRUNCATED = -2,
  ERR_BAD_VERSION = -3,
  ERR_UNKNOWN_TYPE = -4,
  ERR_FIELD_RANGE = -5,
};

// Sets up a frame with version, type and destination; everything else zero.
void initFrame(Frame& frame, MsgType type, uint32_t dst_id = kDestGateway);

// Encodes frame into out. Returns the number of bytes written, or a negative
// Result. Never writes more than kMaxFrameSize bytes.
int encode(const Frame& frame, uint8_t* out, size_t out_cap);

// Decodes a frame. Bytes after the known body are ignored, so a newer sender
// can append fields without breaking older receivers.
Result decode(const uint8_t* in, size_t len, Frame& out);

// Short lowercase name ("battery_status"), or "unknown".
const char* msgTypeName(uint8_t msg_type);
const char* resultName(int result);

inline uint8_t attemptOf(const Header& h) {
  return (h.flags & kAttemptMask) >> kAttemptShift;
}

}  // namespace proto
}  // namespace solaris
