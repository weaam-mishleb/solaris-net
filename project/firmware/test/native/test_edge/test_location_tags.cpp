// Edge location (LOCATION) and BLE tags (TAG_REPORT), spec 004.
#include <string.h>
#include <unity.h>

#include <vector>

#include "solaris/edge/duty_cycle.h"
#include "solaris/edge/location.h"
#include "solaris/edge/tags.h"
#include "solaris/mock_mesh.h"

using namespace solaris;
using namespace solaris::edge;

static const uint32_t kEdgeId = 0x0000E001;
static const uint32_t kGatewayId = 0x0000B001;

static LocationMemory noFix() {
  LocationMemory m;
  memset(&m, 0, sizeof(m));
  return m;
}

static GpsFix fix(int32_t lat_e7, int32_t lon_e7, uint8_t sats, int32_t alt_mm = 120500) {
  GpsFix f;
  f.valid = true;
  f.lat_e7 = lat_e7;
  f.lon_e7 = lon_e7;
  f.alt_mm = alt_mm;
  f.satellites = sats;
  return f;
}

// ---- location ------------------------------------------------------------------

static void test_no_location_before_the_first_fix() {
  LocationMemory m = noFix();
  proto::Location loc;
  TEST_ASSERT_FALSE(locationFrom(m, 5000, loc));
  TEST_ASSERT_EQUAL_UINT16(proto::kFixAgeStale, fixAgeS(m, 5000));

  GpsFix none = fix(321054000, 351742000, 0);  // no satellites: not a fix
  TEST_ASSERT_FALSE(recordFix(m, none, 5000));
  none = fix(321054000, 351742000, 5);
  none.valid = false;
  TEST_ASSERT_FALSE(recordFix(m, none, 5000));
  TEST_ASSERT_FALSE(recordFix(m, fix(0, 0, 5), 5000));  // receiver default, not a place
  TEST_ASSERT_FALSE(recordFix(m, fix(950000000, 0, 5), 5000));
  TEST_ASSERT_FALSE(m.have_fix);
}

static void test_location_keeps_the_last_fix_and_its_age() {
  LocationMemory m = noFix();
  TEST_ASSERT_TRUE(recordFix(m, fix(321054000, 351742000, 7), 10000));
  proto::Location loc;
  TEST_ASSERT_TRUE(locationFrom(m, 10000, loc));
  TEST_ASSERT_EQUAL_INT32(321054000, loc.lat_e7);
  TEST_ASSERT_EQUAL_INT32(351742000, loc.lon_e7);
  TEST_ASSERT_EQUAL_INT16(120, loc.alt_m);
  TEST_ASSERT_EQUAL_UINT8(7, loc.satellites);
  TEST_ASSERT_EQUAL_UINT16(0, loc.fix_age_s);

  // The GPS lost the sky for 15 minutes: same place, older fix.
  TEST_ASSERT_TRUE(locationFrom(m, 10000 + 900000, loc));
  TEST_ASSERT_EQUAL_INT32(321054000, loc.lat_e7);
  TEST_ASSERT_EQUAL_UINT16(900, loc.fix_age_s);

  // 18+ hours: stale.
  TEST_ASSERT_EQUAL_UINT16(proto::kFixAgeStale, fixAgeS(m, 10000 + 70000ULL * 1000));
}

static void test_gps_power_policy() {
  LocationMemory m = noFix();
  TEST_ASSERT_TRUE(gpsWanted(m, 0, 3600));  // no fix yet: on until there is one
  recordFix(m, fix(321054000, 351742000, 6), 1000);
  TEST_ASSERT_TRUE(gpsWanted(m, 2000, 0));               // 0 = always on (field test)
  TEST_ASSERT_FALSE(gpsWanted(m, 2000, 3600));           // fresh fix: off
  TEST_ASSERT_TRUE(gpsWanted(m, 1000 + 3600000, 3600));  // an hour old: on again
}

static void test_unix_time_from_gps() {
  TEST_ASSERT_EQUAL_UINT32(1764000000u, unixFromUtc(2025, 11, 24, 16, 0, 0));
  TEST_ASSERT_EQUAL_UINT32(1798761600u, unixFromUtc(2027, 1, 1, 0, 0, 0));
  TEST_ASSERT_EQUAL_UINT32(1709164800u, unixFromUtc(2024, 2, 29, 0, 0, 0));  // leap day
  TEST_ASSERT_EQUAL_UINT32(0, unixFromUtc(1980, 1, 6, 0, 0, 0));  // receiver default date
  TEST_ASSERT_EQUAL_UINT32(0, unixFromUtc(2026, 13, 1, 0, 0, 0));
}

// ---- tag_id from advertisements (Q2) -------------------------------------------

static const uint8_t kUuid[16] = {0xE2, 0xC5, 0x6D, 0xB5, 0xDF, 0xFB, 0x48, 0xD2,
                                  0xB0, 0x60, 0xD0, 0xF5, 0xA7, 0x10, 0x96, 0xE0};

// Flags + iBeacon, as a beacon sends it.
static size_t ibeacon(uint8_t* out, uint16_t major, uint16_t minor, const uint8_t* uuid = kUuid) {
  size_t n = 0;
  const uint8_t flags[] = {0x02, 0x01, 0x06};
  memcpy(out, flags, sizeof(flags));
  n += sizeof(flags);
  out[n++] = 0x1A;
  out[n++] = 0xFF;
  const uint8_t prefix[] = {0x4C, 0x00, 0x02, 0x15};
  memcpy(out + n, prefix, 4);
  n += 4;
  memcpy(out + n, uuid, 16);
  n += 16;
  out[n++] = (uint8_t)(major >> 8);
  out[n++] = (uint8_t)major;
  out[n++] = (uint8_t)(minor >> 8);
  out[n++] = (uint8_t)minor;
  out[n++] = 0xC5;  // measured power
  return n;
}

static size_t eddystoneUid(uint8_t* out, const uint8_t* ns10, const uint8_t* inst6) {
  size_t n = 0;
  const uint8_t head[] = {0x02, 0x01, 0x06, 0x03, 0x03, 0xAA, 0xFE, 0x17, 0x16, 0xAA, 0xFE, 0x00, 0xEE};
  memcpy(out, head, sizeof(head));
  n += sizeof(head);
  memcpy(out + n, ns10, 10);
  n += 10;
  memcpy(out + n, inst6, 6);
  n += 6;
  out[n++] = 0;  // RFU
  out[n++] = 0;
  return n;
}

static void test_ibeacon_tag_id_is_major_minor() {
  uint8_t adv[31];
  size_t n = ibeacon(adv, 0x0001, 0xA1B2);
  uint32_t id = 0;
  TEST_ASSERT_EQUAL(TAG_IBEACON, tagFromAdvertisement(adv, n, anyTag(), id));
  TEST_ASSERT_EQUAL_HEX32(0x0001A1B2, id);
}

static void test_eddystone_uid_tag_id_is_last_4_instance_bytes() {
  const uint8_t ns[10] = {0xED, 0xD1, 0xEB, 0xEA, 0xC0, 0x4E, 0x5D, 0xEF, 0xA0, 0x17};
  const uint8_t inst[6] = {0x00, 0x11, 0x22, 0x33, 0x44, 0x55};
  uint8_t adv[31];
  size_t n = eddystoneUid(adv, ns, inst);
  uint32_t id = 0;
  TEST_ASSERT_EQUAL(TAG_EDDYSTONE_UID, tagFromAdvertisement(adv, n, anyTag(), id));
  TEST_ASSERT_EQUAL_HEX32(0x22334455, id);

  TagFilter f = anyTag();
  TEST_ASSERT_TRUE(setNamespaceFilter(f, "edd1ebeac04e5defa017"));
  TEST_ASSERT_EQUAL(TAG_EDDYSTONE_UID, tagFromAdvertisement(adv, n, f, id));
  TEST_ASSERT_TRUE(setNamespaceFilter(f, "00000000000000000000"));
  TEST_ASSERT_EQUAL(TAG_NONE, tagFromAdvertisement(adv, n, f, id));
}

static void test_uuid_filter_keeps_other_beacons_out() {
  TagFilter f = anyTag();
  TEST_ASSERT_TRUE(setUuidFilter(f, "E2C56DB5-DFFB-48D2-B060-D0F5A71096E0"));
  uint8_t adv[31];
  uint32_t id = 0;
  TEST_ASSERT_EQUAL(TAG_IBEACON, tagFromAdvertisement(adv, ibeacon(adv, 1, 2), f, id));

  uint8_t other[16];
  memset(other, 0x11, sizeof(other));
  TEST_ASSERT_EQUAL(TAG_NONE, tagFromAdvertisement(adv, ibeacon(adv, 1, 2, other), f, id));

  TEST_ASSERT_FALSE(setUuidFilter(f, "E2C56DB5"));  // too short
  TEST_ASSERT_TRUE(setUuidFilter(f, ""));           // clears it
  TEST_ASSERT_FALSE(f.match_uuid);
}

static void test_other_and_broken_advertisements_are_ignored() {
  uint32_t id = 0;
  // A phone's ordinary advertisement: flags + a 128-bit service UUID + a name.
  const uint8_t phone[] = {0x02, 0x01, 0x1A, 0x05, 0x09, 'P', 'i', 'x', 'l', 0x03, 0xFF, 0x06, 0x00};
  TEST_ASSERT_EQUAL(TAG_NONE, tagFromAdvertisement(phone, sizeof(phone), anyTag(), id));

  // iBeacon cut short, and a length that runs past the end.
  uint8_t adv[31];
  size_t n = ibeacon(adv, 1, 2);
  TEST_ASSERT_EQUAL(TAG_NONE, tagFromAdvertisement(adv, n - 3, anyTag(), id));
  const uint8_t bad[] = {0x02, 0x01, 0x06, 0x30, 0xFF, 0x4C};
  TEST_ASSERT_EQUAL(TAG_NONE, tagFromAdvertisement(bad, sizeof(bad), anyTag(), id));
  TEST_ASSERT_EQUAL(TAG_NONE, tagFromAdvertisement(adv, 0, anyTag(), id));
}

// ---- tag table and TAG_REPORT ----------------------------------------------------

static void test_table_keeps_strongest_rssi_and_last_heard() {
  TagTable t;
  t.heard(0xA1, -80, 100);
  t.heard(0xA1, -60, 900);
  t.heard(0xA1, -75, 2500);
  TEST_ASSERT_EQUAL_UINT8(1, t.count());
  TEST_ASSERT_EQUAL_INT16(-60, t.at(0).rssi);
  TEST_ASSERT_EQUAL_UINT32(2500, t.at(0).last_ms);
}

static void test_full_table_replaces_the_weakest() {
  TagTable t;
  for (uint32_t i = 0; i < kMaxTrackedTags; i++) t.heard(i, -60 - (int)(i % 30), 0);
  t.heard(1000, -95, 0);  // weaker than all: left out
  t.heard(1001, -40, 0);  // stronger: in, instead of the weakest
  TEST_ASSERT_EQUAL_UINT8(kMaxTrackedTags, t.count());
  TEST_ASSERT_EQUAL_UINT32(2, t.dropped());
  bool weak_in = false, strong_in = false;
  for (uint8_t i = 0; i < t.count(); i++) {
    if (t.at(i).tag_id == 1000) weak_in = true;
    if (t.at(i).tag_id == 1001) strong_in = true;
  }
  TEST_ASSERT_FALSE(weak_in);
  TEST_ASSERT_TRUE(strong_in);
}

static void test_reports_split_strongest_first_with_position() {
  TagTable t;
  for (uint32_t i = 0; i < 30; i++) t.heard(0x7E570000u + i, -50 - (int)i, 1000);
  LocationMemory where = noFix();
  recordFix(where, fix(321054000, 351742000, 8), 0);

  proto::TagReport r[kMaxTagFrames];
  uint8_t n = buildTagReports(t, where, 4000, 4000, 22, r, kMaxTagFrames);
  TEST_ASSERT_EQUAL_UINT8(2, n);  // 30 tags = 22 + 8
  TEST_ASSERT_EQUAL_UINT8(22, r[0].count);
  TEST_ASSERT_EQUAL_UINT8(8, r[1].count);
  TEST_ASSERT_EQUAL_HEX32(0x7E570000u, r[0].tags[0].tag_id);  // strongest first
  TEST_ASSERT_EQUAL_INT8(-50, r[0].tags[0].rssi);
  TEST_ASSERT_EQUAL_HEX32(0x7E570000u + 29, r[1].tags[7].tag_id);
  TEST_ASSERT_EQUAL_UINT8(3, r[0].tags[0].age_s);  // heard at 1 s, frame at 4 s
  for (uint8_t i = 0; i < n; i++) {
    TEST_ASSERT_EQUAL_INT32(321054000, r[i].lat_e7);
    TEST_ASSERT_EQUAL_INT32(351742000, r[i].lon_e7);
    TEST_ASSERT_EQUAL_UINT16(4, r[i].fix_age_s);
  }

  // 917-920 MHz profile: 12 per frame -> 3 frames.
  TEST_ASSERT_EQUAL_UINT8(3, buildTagReports(t, where, 4000, 4000, 12, r, kMaxTagFrames));
}

static void test_reports_without_fix_say_stale_and_empty_table_sends_nothing() {
  TagTable t;
  proto::TagReport r[kMaxTagFrames];
  TEST_ASSERT_EQUAL_UINT8(0, buildTagReports(t, noFix(), 0, 0, 22, r, kMaxTagFrames));

  t.heard(0xA1B2, 5, 0);  // a bogus positive RSSI is clamped
  TEST_ASSERT_EQUAL_UINT8(1, buildTagReports(t, noFix(), 0, 400000, 22, r, kMaxTagFrames));
  TEST_ASSERT_EQUAL_INT32(0, r[0].lat_e7);
  TEST_ASSERT_EQUAL_UINT16(proto::kFixAgeStale, r[0].fix_age_s);
  TEST_ASSERT_EQUAL_INT8(0, r[0].tags[0].rssi);
  TEST_ASSERT_EQUAL_UINT8(255, r[0].tags[0].age_s);  // 400 s: capped
}

static void test_location_and_tags_reach_the_gateway() {
  MockMeshBus bus;
  MockMeshComm edge(bus, kEdgeId, edgeMeshConfig(defaultNodeConfig()));
  MeshConfig gc;
  gc.role = ROLE_GATEWAY;
  MockMeshComm gw(bus, kGatewayId, gc);
  std::vector<proto::Frame> rx;
  gw.onReceive([&](const proto::Frame& f, const RxInfo&) { rx.push_back(f); });

  LocationMemory where = noFix();
  TEST_ASSERT_EQUAL(LOCATION_NO_FIX, sendLocation(edge, where, 0));  // no fix: nothing sent
  recordFix(where, fix(321054000, 351742000, 9), 0);
  TEST_ASSERT_EQUAL(LOCATION_SENT, sendLocation(edge, where, 2000));

  TagTable t;
  for (uint32_t i = 0; i < 25; i++) t.heard(0x00010000u + i, -60, 1000);
  TagSendResult s = sendTagReports(edge, t, where, 2000, 2000, 22);
  TEST_ASSERT_EQUAL_UINT8(2, s.frames);
  TEST_ASSERT_EQUAL_UINT8(25, s.tags);
  bus.advance(10000);

  TEST_ASSERT_EQUAL(3, (int)rx.size());
  TEST_ASSERT_EQUAL_UINT8(proto::MSG_LOCATION, rx[0].header.msg_type);
  TEST_ASSERT_EQUAL_UINT16(2, rx[0].body.location.fix_age_s);
  TEST_ASSERT_EQUAL_UINT8(9, rx[0].body.location.satellites);
  TEST_ASSERT_EQUAL_UINT8(proto::MSG_TAG_REPORT, rx[1].header.msg_type);
  TEST_ASSERT_EQUAL_UINT8(22, rx[1].body.tags.count);
  TEST_ASSERT_EQUAL_UINT8(3, rx[2].body.tags.count);
  TEST_ASSERT_EQUAL_INT32(321054000, rx[2].body.tags.lat_e7);
}

void run_location_tags_tests() {
  RUN_TEST(test_no_location_before_the_first_fix);
  RUN_TEST(test_location_keeps_the_last_fix_and_its_age);
  RUN_TEST(test_gps_power_policy);
  RUN_TEST(test_unix_time_from_gps);
  RUN_TEST(test_ibeacon_tag_id_is_major_minor);
  RUN_TEST(test_eddystone_uid_tag_id_is_last_4_instance_bytes);
  RUN_TEST(test_uuid_filter_keeps_other_beacons_out);
  RUN_TEST(test_other_and_broken_advertisements_are_ignored);
  RUN_TEST(test_table_keeps_strongest_rssi_and_last_heard);
  RUN_TEST(test_full_table_replaces_the_weakest);
  RUN_TEST(test_reports_split_strongest_first_with_position);
  RUN_TEST(test_reports_without_fix_say_stale_and_empty_table_sends_nothing);
  RUN_TEST(test_location_and_tags_reach_the_gateway);
}
