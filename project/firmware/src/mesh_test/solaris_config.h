// Build-time settings for the T-Beam Supreme mesh firmware. Every value can
// be overridden with -D in platformio.ini (or platformio.local.ini).
#pragma once

// ---- Radio -----------------------------------------------------------------
// Our boards are the 433 MHz version of the T-Beam Supreme. MeshCore has no
// preset for 433 MHz, so these are ours. Before any outdoor test, check the
// Israeli Ministry of Communications rules for the 433.05-434.79 MHz band
// (allowed power and duty cycle) and lower LORA_TX_POWER if needed.
#ifndef LORA_FREQ
#define LORA_FREQ 433.875
#endif
#ifndef LORA_BW
#define LORA_BW 62.5
#endif
#ifndef LORA_SF
#define LORA_SF 8
#endif
#ifndef LORA_CR
#define LORA_CR 5
#endif
// dBm at the SX1262. 10 dBm until the legal limit is confirmed; the board can
// do 22. Bench tests with both boards on one desk need far less.
#ifndef SOLARIS_TX_POWER_DBM
#define SOLARIS_TX_POWER_DBM 10
#endif

// ---- Network key -------------------------------------------------------------
// 16-byte AES key of the private Phase B test channel, as 32 hex characters.
// Every test board must use the same key. This default is public and for the
// bench only. Research R4 replaces the shared key with per-node keys (Yair).
#ifndef SOLARIS_CHANNEL_KEY_HEX
#define SOLARIS_CHANNEL_KEY_HEX "534f4c415249532d4445562d4b455931"  // "SOLARIS-DEV-KEY1"
#endif

// ---- Reporting (node role) -----------------------------------------------
#ifndef SOLARIS_HEARTBEAT_S
#define SOLARIS_HEARTBEAT_S 30
#endif
#ifndef SOLARIS_BATTERY_S
#define SOLARIS_BATTERY_S 60
#endif
#ifndef SOLARIS_NETSTAT_S
#define SOLARIS_NETSTAT_S 300
#endif
// Each interval is stretched by a random 0..N% so nodes switched on together
// drift apart instead of colliding every cycle.
#ifndef SOLARIS_INTERVAL_JITTER_PCT
#define SOLARIS_INTERVAL_JITTER_PCT 10
#endif

// Sets the low_battery status bit (contract status bitfield).
#ifndef SOLARIS_LOW_BATT_MV
#define SOLARIS_LOW_BATT_MV 3400
#endif

#define SOLARIS_FW_MAJOR 0
#define SOLARIS_FW_MINOR 2
#define SOLARIS_FW_PATCH 0
