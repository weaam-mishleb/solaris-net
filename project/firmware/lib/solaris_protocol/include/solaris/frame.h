// Solaris Protocol v1: the over-the-air application frame.
//
// Contract: specs/001-sensor-mesh-network/contracts/binary-protocol.md. This header
// is the single place in firmware where its codes and sizes are defined
// (constitution III); the Python mirror is tools/solaris_proto/frame.py and both
// are checked against test/vectors/frames.json.
//
// Pure C++, no Arduino or heap: builds for the ESP32 and for `pio test -e native`.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace solaris {
namespace proto {

const uint8_t kVersion = 1;
const size_t kHeaderSize = 22;
const size_t kAuthTagSize = 8;

// Largest frame MeshCore can carry for us, measured against MeshCore source
// (commit 75b04ef): 165 bytes inside a channel GRP_DATA packet, 167 inside a
// peer datagram. We use the smaller so frames fit either transport.
const size_t kMaxFrameSize = 165;
const size_t kMaxBodySize = kMaxFrameSize - kHeaderSize;

// GRP_DATA data-type for Solaris frames (MeshCore testing range FF00-FFFF).
const uint16_t kMeshCoreDataType = 0xFF53;

// ver_flags byte
const uint8_t kVersionShift = 4;
const uint8_t kFlagAckReq = 0x08;
const uint8_t kFlagAuth = 0x04;
const uint8_t kPriorityMask = 0x03;  // 0 = highest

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
  MSG_LOCATION = 0x0A,    // OQ-3
  MSG_TAG_REPORT = 0x0B,  // OQ-12, spec 004 FR-004
  MSG_POLL = 0x0C,           // polling demo (SCRUM-62): Gateway -> every node
  MSG_POLL_RESPONSE = 0x0D,  // polling demo (SCRUM-62): node -> Gateway
  MSG_SENSOR_BATCH = 0x0E,   // SCRUM-37/81: compact SENSOR_DATA, several samples per frame
};
const uint8_t kMaxMsgType = 0x0E;

// header.device_id of a frame for every node (POLL).
const uint32_t kBroadcastDeviceId = 0xFFFFFFFF;

// status bitfield
const uint8_t kStatusSensorFault = 0x01;
const uint8_t kStatusLowBattery = 0x02;
const uint8_t kStatusThresholdCrossed = 0x04;
const uint8_t kStatusConfigPendingApply = 0x08;
const uint8_t kStatusClockUnsynced = 0x10;
const uint8_t kStatusRtcReset = 0x20;
const uint8_t kStatusOtaInProgress = 0x40;

// ERROR codes
const uint16_t E_MALFORMED = 0x0001;
const uint16_t E_UNSUPPORTED = 0x0002;
const uint16_t E_AUTH_FAIL = 0x0003;
const uint16_t E_REPLAY = 0x0004;
const uint16_t E_CFG_INVALID = 0x0010;
const uint16_t E_CMD_UNKNOWN = 0x0011;
const uint16_t E_SENSOR_FAULT = 0x0020;
const uint16_t E_HW_FAULT = 0x0021;
const uint16_t E_OTA_FAIL = 0x0030;

// COMMAND codes
const uint8_t CMD_REPORT_NOW = 0x01;
const uint8_t CMD_REBOOT = 0x02;
const uint8_t CMD_IDENTIFY = 0x03;
const uint8_t CMD_OTA_BEGIN = 0x04;
const uint8_t CMD_FACTORY_RESET = 0x05;

// CONFIG_UPDATE TLV tags
const uint8_t CFG_REPORT_INTERVAL_S = 0x01;   // u32
const uint8_t CFG_HEARTBEAT_EVERY_N = 0x02;   // u8
const uint8_t CFG_LOW_BATT_MV = 0x03;         // u16
const uint8_t CFG_LOW_BATT_INTERVAL_MULT = 0x04;  // u8
const uint8_t CFG_RX_WINDOW_MS = 0x05;        // u16
const uint8_t CFG_RETRY_LIMIT = 0x06;         // u8
const uint8_t CFG_TTL_HOPS = 0x07;            // u8
const uint8_t CFG_ACK_POLICY = 0x08;          // u16, bit n = ACK msg_type n
const uint8_t CFG_THRESHOLD = 0x10;           // sensor_id u8, low i32, high i32

// Sensor value meaning "read failure".
const int32_t kSensorReadFailure = INT32_MIN;

// Sensor type registry codes (scale, unit and range: sensorTypeInfo()).
const uint8_t SENSOR_TEMPERATURE = 0x01;
const uint8_t SENSOR_HUMIDITY = 0x02;
const uint8_t SENSOR_PRESSURE = 0x03;
const uint8_t SENSOR_ILLUMINANCE = 0x04;
const uint8_t SENSOR_SOIL_MOISTURE = 0x05;
const uint8_t SENSOR_VOLTAGE = 0x06;
// Project types (0x80-0xFE): the T-Beam Supreme's on-board sensors (Edge field demo).
const uint8_t SENSOR_ALTITUDE = 0x80;        // m, barometric
const uint8_t SENSOR_ACCELERATION = 0x81;    // g, one axis
const uint8_t SENSOR_ANGULAR_RATE = 0x82;    // deg/s, one axis
const uint8_t SENSOR_MAGNETIC_FIELD = 0x83;  // uT, one axis
const uint8_t SENSOR_HEADING = 0x84;         // deg from magnetic north
const uint8_t SENSOR_TILT = 0x85;            // deg from level

struct SensorTypeInfo {
  uint8_t code;
  const char* name;
  const char* unit;
  int8_t scale_exp;  // value = raw * 10^scale_exp
  double valid_min;
  double valid_max;
};

// nullptr for codes outside the registry.
const SensorTypeInfo* sensorTypeInfo(uint8_t sensor_type);

struct Header {
  uint8_t version;
  bool ack_req;
  bool auth;
  uint8_t priority;  // 0..3, 0 = highest
  uint8_t msg_type;
  uint32_t device_id;  // sender; the target node for Gateway->node frames
  uint16_t msg_id;     // per-sender rolling id, echoed in ACK/ERROR, kept across retries
  uint16_t epoch;      // sender boot counter
  uint16_t seq;        // per-epoch counter, new for every transmission
  uint32_t timestamp;  // unix seconds, 0 = unknown
  uint8_t status;
  uint16_t battery_mv;  // 0 = not measured
  uint8_t fw_ver[3];    // major, minor, patch
};

const uint8_t kMaxSensorRecords = (kMaxBodySize - 1) / 6;  // 23

struct SensorRecord {
  uint8_t sensor_id;
  uint8_t sensor_type;
  int32_t value;  // scaled integer, see SensorTypeInfo
};

struct SensorData {
  uint8_t count;
  SensorRecord records[kMaxSensorRecords];
};

// SENSOR_BATCH (0x0E): the same readings as SENSOR_DATA, smaller, and several
// samples (measurement times) in one frame. On the wire:
//   sample_count:u8, then per sample:
//     age_s:varint   seconds from the measurement to header.timestamp (<= 65535)
//     count:u8       records in this sample, >= 1
//     count x (sensor_id:u8, sensor_type:u8, value:zigzag varint)
// varint = unsigned LEB128, shortest form, at most 5 bytes; zigzag maps
// 0,-1,1,-2.. to 0,1,2,3.. so small values of either sign take 1-2 bytes.
// Every value is absolute: a sample may leave out readings that did not change
// since the sample before it in the same frame, and a lost frame loses only its own.
const uint8_t kMaxBatchSamples = 16;
const uint8_t kMaxBatchRecords = (kMaxBodySize - 3) / 3;  // 46: one sample of 3-byte records
const uint16_t kMaxBatchAgeS = 0xFFFF;

struct BatchSample {
  uint16_t age_s;
  uint8_t first;  // index of its first record in SensorBatch.records
  uint8_t count;
};

struct SensorBatch {
  uint8_t sample_count;
  BatchSample samples[kMaxBatchSamples];
  uint8_t record_count;  // all samples together
  SensorRecord records[kMaxBatchRecords];
};

// Appends a sample of n records measured age_s seconds before the frame's
// timestamp. False (and nothing added) if the batch is full or the body would no
// longer fit in a frame.
bool addBatchSample(SensorBatch& batch, uint16_t age_s, const SensorRecord* records, uint8_t n);
// Body size on the wire (without header or auth tag).
size_t sensorBatchBodySize(const SensorBatch& batch);
// Copies to `out` the records of `cur` whose sensor_id is not in `prev` or whose
// value differs ("only what changed"). Returns how many.
uint8_t changedRecords(const SensorRecord* prev, uint8_t prev_n, const SensorRecord* cur, uint8_t n,
                       SensorRecord* out);

struct DeviceStatus {
  uint8_t reset_reason;
  uint32_t uptime_s;
  uint32_t free_heap;
  uint8_t state;  // 1 = onboarding
};

struct BatteryStatus {
  uint8_t pct;
  uint8_t charging;
  uint16_t solar_mv;
};

// Raw TLV items; iterate with nextConfigItem().
struct ConfigUpdate {
  uint16_t config_version;
  uint8_t tlv_len;
  uint8_t tlv[kMaxBodySize - 2];
};

struct ConfigItem {
  uint8_t tag;
  uint8_t len;
  const uint8_t* value;
};

struct Command {
  uint16_t cmd_id;
  uint32_t gw_seq;
  uint8_t cmd;
  uint8_t params_len;
  uint8_t params[kMaxBodySize - 7];
};

struct Ack {
  uint16_t acked_msg_id;
  uint8_t result;
  bool has_gw_time;  // Gateway->node ACKs always carry it
  uint32_t gw_time;
  uint8_t embedded_len;  // optional CONFIG_UPDATE/COMMAND frame, 0 = none
  uint8_t embedded[kMaxBodySize - 7];
};

struct Error {
  uint16_t ref_msg_id;
  uint16_t code;
  uint16_t detail;
};

struct NetworkStatus {
  uint8_t hops;
  int8_t rssi;
  int8_t snr_q4;  // SNR dB * 4
  uint8_t neighbor_count;
  uint16_t tx_retries;
  uint16_t tx_drops;
};

// Polling demo (SCRUM-62, MQTT contract v0.2). The Gateway asks every node at once;
// each node answers after its own delay with what it measured on the POLL.
struct Poll {
  uint32_t poll_id;  // set by the Gateway software, echoed in every answer
};

struct PollResponse {
  uint32_t poll_id;     // the POLL this answers
  int8_t node_rssi;     // dBm, the POLL as this node heard it
  int8_t node_snr_q4;   // SNR dB * 4, the POLL as this node heard it
  uint8_t battery_pct;  // 0-100; 255 = no battery reading
};
const uint8_t kBatteryPctUnknown = 255;

// Positions in degrees x 10^7 (GPS resolution is far coarser than 1 cm).
const int32_t kMaxLatE7 = 900000000;
const int32_t kMaxLonE7 = 1800000000;
// fix_age_s value meaning "this old or older": the position is stale.
const uint16_t kFixAgeStale = 0xFFFF;

struct Location {
  int32_t lat_e7;      // -90..90 degrees
  int32_t lon_e7;      // -180..180 degrees
  int16_t alt_m;       // metres above sea level
  uint8_t satellites;  // >= 1. 0 would mean "no fix": such a frame is never sent and is rejected
  uint16_t fix_age_s;  // seconds from the fix to this frame's timestamp; kFixAgeStale = stale
};

const uint8_t kTagReportFixedSize = 11;  // lat_e7, lon_e7, fix_age_s, count
const uint8_t kMaxTagRecords = (kMaxBodySize - kTagReportFixedSize) / 6;  // 22

struct TagRecord {
  uint32_t tag_id;  // the BLE beacon's fixed 32-bit id
  int8_t rssi;      // dBm, -127..0: the beacon's signal at this node, strongest in the scan
  uint8_t age_s;    // seconds since last heard, at this frame's timestamp; 255 = that or more
};

// BLE tags a node heard, with the node's own position, so each report stands on
// its own. More tags than kMaxTagRecords go in more frames in the same cycle.
struct TagReport {
  int32_t lat_e7;      // as Location
  int32_t lon_e7;
  uint16_t fix_age_s;  // as Location; kFixAgeStale = no usable position, tags are not placed
  uint8_t count;
  TagRecord tags[kMaxTagRecords];
};

struct Frame {
  Header header;
  union {
    SensorData sensor;
    SensorBatch batch;
    DeviceStatus device;
    BatteryStatus battery;
    ConfigUpdate config;
    Command command;
    Ack ack;
    Error error;
    NetworkStatus network;
    Location location;
    TagReport tags;
    Poll poll;
    PollResponse poll_response;
  } body;  // HEARTBEAT has no body
  uint8_t auth_tag[kAuthTagSize];  // only on the wire when header.auth
};

enum Result {
  OK = 0,
  ERR_BUFFER_TOO_SMALL = -1,
  ERR_TRUNCATED = -2,
  ERR_TOO_LARGE = -3,
  ERR_BAD_VERSION = -4,
  ERR_UNKNOWN_TYPE = -5,
  ERR_BAD_LENGTH = -6,   // body length does not fit the type (validation rule 5)
  ERR_FIELD_RANGE = -7,
  ERR_AUTH_REQUIRED = -8,  // CONFIG_UPDATE / COMMAND without the auth flag
};

// Clears the frame and sets version, type, and the type's default priority and ACK.
void initFrame(Frame& frame, MsgType type);

// Writes header + body (+ auth_tag when header.auth). Returns bytes written or a
// negative Result. An auth tag covers bytes [0, len - 8); compute it after
// encoding and write it into the last 8 bytes.
int encode(const Frame& frame, uint8_t* out, size_t out_cap);

// Structural checks only (validation rules 1 and 5). Sender approval, replay and
// tag verification (rules 2-4) belong to the receiver.
Result decode(const uint8_t* in, size_t len, Frame& out);

// Walks CONFIG_UPDATE items. Start with offset = 0; returns false at the end.
bool nextConfigItem(const ConfigUpdate& cfg, size_t& offset, ConfigItem& item);
// Appends one item; returns false if it does not fit.
bool addConfigItem(ConfigUpdate& cfg, uint8_t tag, const void* value, uint8_t len);

// Per-type defaults from the contract's message table.
uint8_t defaultPriority(uint8_t msg_type);
bool defaultAck(uint8_t msg_type);
bool requiresAuth(uint8_t msg_type);
// ACK policy bitmask with the contract defaults (bit n = ACK msg_type n).
uint16_t defaultAckPolicy();
// Node->Gateway types (telemetry); the rest flow Gateway->node or both ways.
bool isUplinkType(uint8_t msg_type);

const char* msgTypeName(uint8_t msg_type);
const char* resultName(int result);
// Wire ERROR code for a decode failure: E_UNSUPPORTED or E_MALFORMED.
uint16_t errorCodeFor(Result r);

}  // namespace proto
}  // namespace solaris
