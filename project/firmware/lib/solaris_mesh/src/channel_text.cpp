#include "solaris/channel_text.h"

#include <stdio.h>
#include <string.h>

namespace solaris {

bool parseChannelText(const uint8_t* data, size_t len, ChannelText& out) {
  if (len < 5) return false;
  memset(&out, 0, sizeof(out));
  memcpy(&out.timestamp, data, 4);  // little-endian, as every ESP32 and MeshCore app writes it
  out.txt_type = data[4];
  if ((out.txt_type >> 2) != 0) return false;

  const char* body = (const char*)&data[5];
  size_t n = 0;
  while (n < len - 5 && body[n] != 0) n++;  // up to the padding

  // "<sender>: <text>". MeshCore names cannot contain ':' followed by a space at
  // the start of a message, so the first ": " ends the sender.
  size_t text_at = 0;
  for (size_t i = 0; i + 1 < n && i <= ChannelText::kMaxSender; i++) {
    if (body[i] == ':' && body[i + 1] == ' ') {
      memcpy(out.sender, body, i);
      out.sender[i] = 0;
      text_at = i + 2;
      break;
    }
  }
  size_t text_len = n - text_at;
  if (text_len > ChannelText::kMaxText) text_len = ChannelText::kMaxText;
  memcpy(out.text, body + text_at, text_len);
  out.text[text_len] = 0;
  return true;
}

size_t buildChannelText(uint32_t timestamp, const char* sender, const char* text, uint8_t* out, size_t cap) {
  size_t sender_len = strlen(sender);
  if (sender_len == 0 || sender_len > ChannelText::kMaxSender) return 0;
  size_t prefix = sender_len + 2;
  size_t text_len = strlen(text);
  if (prefix + text_len > ChannelText::kMaxText) text_len = ChannelText::kMaxText - prefix;
  // Do not cut a UTF-8 character (Hebrew is 2 bytes each) in half.
  while (text_len > 0 && ((uint8_t)text[text_len] & 0xC0) == 0x80) text_len--;
  size_t total = 5 + prefix + text_len;
  if (cap < total) return 0;
  memcpy(out, &timestamp, 4);
  out[4] = 0;  // plain text
  memcpy(out + 5, sender, sender_len);
  out[5 + sender_len] = ':';
  out[6 + sender_len] = ' ';
  memcpy(out + 5 + prefix, text, text_len);
  return total;
}

int jsonString(const char* s, char* buf, size_t cap) {
  size_t pos = 0;
  if (cap < 3) return -1;
  buf[pos++] = '"';
  for (const unsigned char* p = (const unsigned char*)s; *p; p++) {
    char esc[7];
    size_t n;
    if (*p == '"' || *p == '\\') {
      esc[0] = '\\';
      esc[1] = (char)*p;
      n = 2;
    } else if (*p < 0x20) {
      snprintf(esc, sizeof(esc), "\\u%04x", (unsigned)*p);
      n = 6;
    } else {
      esc[0] = (char)*p;
      n = 1;
    }
    if (pos + n + 2 > cap) return -1;  // room for the closing quote and NUL
    memcpy(buf + pos, esc, n);
    pos += n;
  }
  buf[pos++] = '"';
  buf[pos] = 0;
  return (int)pos;
}

}  // namespace solaris
