// Build-time settings for the T-Beam Supreme firmwares (test node/sink, relay). Every value can
// be overridden with -D in platformio.ini (or platformio.local.ini).
#pragma once

// ---- Radio -----------------------------------------------------------------
// LORA_FREQ / LORA_BW / LORA_SF / LORA_CR are build flags in platformio.ini,
// because MeshCore's radio code needs them too. Before any outdoor test, check
// the Israeli rules for 433.05-434.79 MHz (power, duty cycle), contract OQ-9.
#if !defined(LORA_FREQ) || !defined(LORA_BW) || !defined(LORA_SF) || !defined(LORA_CR)
#error "Radio settings come from platformio.ini [tbeam_base] build_flags"
#endif
// dBm at the SX1262: 22, the most it can do, since 20.12 (with SF10 / CR 4/6). 20 dBm
// from 17.12 (Boaz, after the 13.12 range test), 10 dBm before. Each step costs current
// while transmitting (~+100 mA from 10 to 20 dBm). Bench tests with both boards on one
// desk need far less: build with -D SOLARIS_TX_POWER_DBM=2 (the _918 envs do).
#ifndef SOLARIS_TX_POWER_DBM
#define SOLARIS_TX_POWER_DBM 22
#endif

// ---- Network key -------------------------------------------------------------
// 16-byte AES key of the private Phase B test channel, as 32 hex characters.
// Every test board must use the same key. This default is public and for the
// bench only. Research R4 replaces the shared key with per-node keys (Yair).
#ifndef SOLARIS_CHANNEL_KEY_HEX
#define SOLARIS_CHANNEL_KEY_HEX "534f4c415249532d4445562d4b455931"  // "SOLARIS-DEV-KEY1"
#endif

// ---- Reporting (node role) -----------------------------------------------
// At SF10 / CR 4/6 (the default since 20.12) every frame is ~3.7x longer on air than at
// SF8 / CR 4/5, so the intervals are 3x longer: a test node then uses ~4.6 % of the
// channel with its ACKs (~3.6 % at SF8 with the short intervals), not ~14 %.
#if defined(LORA_SF) && LORA_SF >= 10
#define SOLARIS_LONG_AIRTIME 1
#else
#define SOLARIS_LONG_AIRTIME 0
#endif
#ifndef SOLARIS_HEARTBEAT_S
#define SOLARIS_HEARTBEAT_S (SOLARIS_LONG_AIRTIME ? 90 : 30)
#endif
#ifndef SOLARIS_BATTERY_S
#define SOLARIS_BATTERY_S (SOLARIS_LONG_AIRTIME ? 180 : 60)
#endif
#ifndef SOLARIS_NETSTAT_S
#define SOLARIS_NETSTAT_S (SOLARIS_LONG_AIRTIME ? 900 : 300)
#endif
// Each interval is stretched by a random 0..N% so nodes switched on together
// drift apart instead of colliding every cycle.
#ifndef SOLARIS_INTERVAL_JITTER_PCT
#define SOLARIS_INTERVAL_JITTER_PCT 10
#endif

// ---- Bench test of LOCATION and TAG_REPORT (spec 004) ----------------------
// The test node has no GPS or BLE code (that is the Edge's job). It sends a
// fixed test position and made-up tags, to check the radio path, the sink's USB
// JSON and the Gateway's translation end to end. 0 turns either off.
#ifndef SOLARIS_LOCATION_S
#define SOLARIS_LOCATION_S (SOLARIS_LONG_AIRTIME ? 360 : 120)
#endif
#ifndef SOLARIS_TAGS_S
#define SOLARIS_TAGS_S (SOLARIS_LONG_AIRTIME ? 540 : 180)
#endif
#ifndef SOLARIS_TEST_TAG_COUNT
#define SOLARIS_TEST_TAG_COUNT 3
#endif
// Most tags per TAG_REPORT. 22 fill a frame; at 917-920 MHz the 400 ms dwell
// time allows 12 at SF8 / BW 125 kHz (platformio.ini [radio_il918]).
#ifndef SOLARIS_MAX_TAGS_PER_FRAME
#define SOLARIS_MAX_TAGS_PER_FRAME 22
#endif
// Test position, degrees x 10^7 (the example position of the MQTT contract).
// It is not a GPS fix: set it to where the bench is.
#ifndef SOLARIS_TEST_LAT_E7
#define SOLARIS_TEST_LAT_E7 321054000
#endif
#ifndef SOLARIS_TEST_LON_E7
#define SOLARIS_TEST_LON_E7 351742000
#endif

// ---- Relay -----------------------------------------------------------------
// NodeConfiguration.ttl_hops (data-model.md): default 6, range 1..16. A flood
// packet that already passed this many relays is not forwarded again.
#ifndef SOLARIS_RELAY_MAX_HOPS
#define SOLARIS_RELAY_MAX_HOPS 6
#endif
// A relay never sleeps (it has to listen), so its own reports cost little energy; the
// air is what they cost, so at SF10 they are 3x further apart too.
#ifndef SOLARIS_RELAY_HEARTBEAT_S
#define SOLARIS_RELAY_HEARTBEAT_S (SOLARIS_LONG_AIRTIME ? 180 : 60)
#endif
#ifndef SOLARIS_RELAY_BATTERY_S
#define SOLARIS_RELAY_BATTERY_S (SOLARIS_LONG_AIRTIME ? 900 : 300)
#endif
#ifndef SOLARIS_RELAY_NETSTAT_S
#define SOLARIS_RELAY_NETSTAT_S (SOLARIS_LONG_AIRTIME ? 900 : 300)
#endif
// 1 = print one JSON line per forwarded packet (bench and range tests).
#ifndef SOLARIS_RELAY_LOG_FORWARDS
#define SOLARIS_RELAY_LOG_FORWARDS 1
#endif

// ---- Adverts (SCRUM-81) ------------------------------------------------------
// Relays and test nodes announce their MeshCore identity by flood at boot (after a
// short random wait) and then every this many seconds, so HQ can name the hashes in
// a path. An advert is ~110 bytes, about 0.6 s on air at SF8. 0 = only at boot.
#ifndef SOLARIS_ADVERT_INTERVAL_S
#define SOLARIS_ADVERT_INTERVAL_S 43200
#endif

// A device counts as a neighbour while heard directly within this window. Keep
// it at least twice the slowest report interval of the nodes around it.
#ifndef SOLARIS_NEIGHBOR_WINDOW_S
#define SOLARIS_NEIGHBOR_WINDOW_S 600
#endif

// Sets the low_battery status bit (contract status bitfield).
#ifndef SOLARIS_LOW_BATT_MV
#define SOLARIS_LOW_BATT_MV 3400
#endif

#define SOLARIS_FW_MAJOR 0
#define SOLARIS_FW_MINOR 2
#define SOLARIS_FW_PATCH 0
