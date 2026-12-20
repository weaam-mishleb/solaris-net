// SCRUM-81: MeshCore channel text, paths in RxInfo, and their JSON.
#include <string.h>
#include <unity.h>

#include "solaris/channel_text.h"
#include "solaris/mesh_comm.h"
#include "solaris/mock_mesh.h"

using namespace solaris;
using namespace solaris::proto;

void setUp() {}
void tearDown() {}

// ---- channel text ----

void test_build_then_parse_gives_sender_and_text() {
  uint8_t buf[5 + ChannelText::kMaxText];
  size_t len = buildChannelText(1765000000u, "HQ", "go to point 3", buf, sizeof(buf));
  TEST_ASSERT_EQUAL_UINT32(5 + 4 + 13, len);
  TEST_ASSERT_EQUAL_UINT8(0, buf[4]);
  TEST_ASSERT_EQUAL_MEMORY("HQ: go to point 3", buf + 5, 17);

  ChannelText m;
  TEST_ASSERT_TRUE(parseChannelText(buf, len, m));
  TEST_ASSERT_EQUAL_UINT32(1765000000u, m.timestamp);
  TEST_ASSERT_EQUAL_STRING("HQ", m.sender);
  TEST_ASSERT_EQUAL_STRING("go to point 3", m.text);
}

// The data MeshCore decrypts is padded to 16-byte blocks with zeros.
void test_parse_stops_at_the_cipher_padding() {
  uint8_t buf[32];
  memset(buf, 0, sizeof(buf));
  size_t len = buildChannelText(7, "Ron", "ok", buf, sizeof(buf));
  TEST_ASSERT_EQUAL_UINT32(5 + 5 + 2, len);
  ChannelText m;
  TEST_ASSERT_TRUE(parseChannelText(buf, 32, m));
  TEST_ASSERT_EQUAL_STRING("Ron", m.sender);
  TEST_ASSERT_EQUAL_STRING("ok", m.text);
}

// A phone app always writes "<name>: "; anything else keeps the whole text.
void test_parse_text_without_sender() {
  const uint8_t data[] = {1, 0, 0, 0, 0, 'h', 'e', 'l', 'l', 'o', ':', 'x'};
  ChannelText m;
  TEST_ASSERT_TRUE(parseChannelText(data, sizeof(data), m));
  TEST_ASSERT_EQUAL_STRING("", m.sender);
  TEST_ASSERT_EQUAL_STRING("hello:x", m.text);
}

// The sender ends at the first ": ", so a colon later in the text stays in it.
void test_parse_keeps_colons_in_the_text() {
  uint8_t buf[64];
  size_t len = buildChannelText(0, "Oshri", "at 12: 30 we go", buf, sizeof(buf));
  ChannelText m;
  TEST_ASSERT_TRUE(parseChannelText(buf, len, m));
  TEST_ASSERT_EQUAL_STRING("Oshri", m.sender);
  TEST_ASSERT_EQUAL_STRING("at 12: 30 we go", m.text);
}

// MeshCore's apps drop txt_type values with bits 2..7 set (signed, CLI): so do we.
void test_parse_rejects_short_and_non_plain() {
  uint8_t buf[32];
  size_t len = buildChannelText(0, "HQ", "x", buf, sizeof(buf));
  ChannelText m;
  TEST_ASSERT_FALSE(parseChannelText(buf, 4, m));
  buf[4] = 2 << 2;
  TEST_ASSERT_FALSE(parseChannelText(buf, len, m));
}

// 160 bytes in all, "<sender>: " included, and a Hebrew letter (2 bytes) is never cut.
void test_long_hebrew_text_is_cut_on_a_character() {
  char text[400] = "";
  for (int i = 0; i < 150; i++) strcat(text, "\xd7\xa9");  // "ש" x 150 = 300 bytes
  uint8_t buf[5 + ChannelText::kMaxText];
  size_t len = buildChannelText(0, "Weaam", text, buf, sizeof(buf));
  size_t body = len - 5;
  TEST_ASSERT_TRUE(body <= ChannelText::kMaxText);
  size_t text_bytes = body - 7;  // "Weaam: "
  TEST_ASSERT_EQUAL_UINT32(0, text_bytes % 2);
  TEST_ASSERT_EQUAL_UINT32(ChannelText::kMaxText - 7 - 1, text_bytes);  // 153 -> 152
  ChannelText m;
  TEST_ASSERT_TRUE(parseChannelText(buf, len, m));
  TEST_ASSERT_EQUAL_UINT32(text_bytes, strlen(m.text));
}

void test_build_refuses_bad_sender_or_small_buffer() {
  uint8_t buf[64];
  TEST_ASSERT_EQUAL_UINT32(0, buildChannelText(0, "", "x", buf, sizeof(buf)));
  TEST_ASSERT_EQUAL_UINT32(0, buildChannelText(0, "123456789012345678901234567890123", "x", buf, sizeof(buf)));
  TEST_ASSERT_EQUAL_UINT32(0, buildChannelText(0, "HQ", "hello", buf, 10));
}

// ---- JSON ----

void test_json_string_escapes() {
  char out[64];
  TEST_ASSERT_EQUAL_INT(20, jsonString("say \"hi\"\\\n", out, sizeof(out)));
  TEST_ASSERT_EQUAL_STRING("\"say \\\"hi\\\"\\\\\\u000a\"", out);
  TEST_ASSERT_EQUAL_INT(4, jsonString("\xd7\xa9", out, sizeof(out)));  // UTF-8 passes through
  TEST_ASSERT_EQUAL_INT(-1, jsonString("too long", out, 8));
}

void test_path_json() {
  RxPath p;
  char out[64];
  TEST_ASSERT_EQUAL_INT(2, pathToJson(p, out, sizeof(out)));
  TEST_ASSERT_EQUAL_STRING("[]", out);
  const uint8_t hashes[] = {0xa1, 0x07};
  p.set(hashes, 1, 2);
  pathToJson(p, out, sizeof(out));
  TEST_ASSERT_EQUAL_STRING("[\"a1\",\"07\"]", out);
  p.set(hashes, 2, 1);  // 2-byte hashes
  pathToJson(p, out, sizeof(out));
  TEST_ASSERT_EQUAL_STRING("[\"a107\"]", out);
  TEST_ASSERT_EQUAL_INT(-1, pathToJson(p, out, 8));
}

void test_path_longer_than_kept_is_cut_to_whole_hashes() {
  uint8_t hashes[96];
  for (int i = 0; i < 96; i++) hashes[i] = (uint8_t)i;
  RxPath p;
  p.set(hashes, 1, 64);  // MeshCore's longest path: all of it is kept
  TEST_ASSERT_EQUAL_UINT8(64, p.count);
  TEST_ASSERT_EQUAL_UINT8(63, p.bytes[63]);
  char out[3 + RxPath::kMaxBytes * 5];  // the size mesh_test uses
  TEST_ASSERT_EQUAL_INT(3 + 64 * 5 - 1 - 1, pathToJson(p, out, sizeof(out)));
  p.set(hashes, 3, 30);  // 90 bytes: more than a packet can carry, 21 hashes of 3 fit in 64
  TEST_ASSERT_EQUAL_UINT8(21, p.count);
  TEST_ASSERT_EQUAL_UINT8(3, p.hash_size);
  p.set(hashes, 9, 2);  // invalid size: taken as 1
  TEST_ASSERT_EQUAL_UINT8(1, p.hash_size);
  TEST_ASSERT_EQUAL_UINT8(2, p.count);
}

// ---- RxInfo carries the transport's path ----

void test_receive_handler_gets_the_path() {
  MockMeshBus bus;
  MeshConfig gcfg;
  gcfg.role = ROLE_GATEWAY;
  MockMeshComm gw(bus, 0x6A7E0001, gcfg);
  MockMeshComm node(bus, 0x5E1F0002);
  const uint8_t hashes[] = {0x3f, 0xc2};
  gw.rx_hops = 2;
  gw.rx_path.set(hashes, 1, 2);
  std::vector<RxInfo> got;
  gw.onReceive([&](const Frame&, const RxInfo& i) { got.push_back(i); });
  Frame f;
  initFrame(f, MSG_HEARTBEAT);
  TEST_ASSERT_TRUE(node.send(f) >= 0);
  bus.advance(5000);
  TEST_ASSERT_EQUAL_UINT32(1, got.size());
  TEST_ASSERT_EQUAL_UINT8(2, got[0].hops);
  TEST_ASSERT_EQUAL_UINT8(2, got[0].path.count);
  TEST_ASSERT_EQUAL_HEX8(0xc2, got[0].path.bytes[1]);
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_build_then_parse_gives_sender_and_text);
  RUN_TEST(test_parse_stops_at_the_cipher_padding);
  RUN_TEST(test_parse_text_without_sender);
  RUN_TEST(test_parse_keeps_colons_in_the_text);
  RUN_TEST(test_parse_rejects_short_and_non_plain);
  RUN_TEST(test_long_hebrew_text_is_cut_on_a_character);
  RUN_TEST(test_build_refuses_bad_sender_or_small_buffer);
  RUN_TEST(test_json_string_escapes);
  RUN_TEST(test_path_json);
  RUN_TEST(test_path_longer_than_kept_is_cut_to_whole_hashes);
  RUN_TEST(test_receive_handler_gets_the_path);
  return UNITY_END();
}
