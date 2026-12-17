// MeshCore channel text (PAYLOAD_TYPE_GRP_TXT) on the Solaris channel, SCRUM-81.
//
// A text is the same packet MeshCore's own apps send to a channel, so a phone with
// the MeshCore app (through any MeshCore companion radio on our radio settings, with
// the Solaris channel key) can read and write them. Inside the channel encryption:
//
//   timestamp:u32 LE | txt_type:u8 | "<sender>: <text>"
//
// txt_type 0 is plain text; MeshCore's apps drop anything with bits 2..7 set. The
// text is not NUL-terminated on the air: it ends at the packet's end, or at the
// first NUL of the cipher block padding.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace solaris {

struct ChannelText {
  static const size_t kMaxSender = 32;
  static const size_t kMaxText = 160;  // MeshCore's MAX_TEXT_LEN, "<sender>: " included

  uint32_t timestamp;  // sender's clock, unix seconds (0 or garbage if it has none)
  uint8_t txt_type;
  char sender[kMaxSender + 1];  // "" if the text had no "<sender>: " prefix
  char text[kMaxText + 1];
};

// Decrypted GRP_TXT data -> ChannelText. False if too short or not plain text.
bool parseChannelText(const uint8_t* data, size_t len, ChannelText& out);

// ChannelText fields -> GRP_TXT data. Long texts are cut to fit kMaxText. Returns
// the length written, or 0 if `cap` is too small or sender is empty or too long.
size_t buildChannelText(uint32_t timestamp, const char* sender, const char* text, uint8_t* out, size_t cap);

// Writes s as a JSON string literal, quotes included. Control characters become
// \uXXXX; bytes >= 0x80 pass as they are (UTF-8). Returns the length, or -1.
int jsonString(const char* s, char* buf, size_t cap);

}  // namespace solaris
