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

// ---- Direct routing (T040) ----------------------------------------------------
// 1 = the test node sends along the path learned from the Gateway's floods, and
// floods again when a direct send misses its ACK.
#ifndef SOLARIS_DIRECT_ROUTING
#define SOLARIS_DIRECT_ROUTING 1
#endif
// A path not confirmed by a Gateway frame for this long makes the next send ask
// for an ACK; unconfirmed for twice this long, it is not used.
#ifndef SOLARIS_ROUTE_CONFIRM_S
#define SOLARIS_ROUTE_CONFIRM_S 300
#endif
// At most one such ACK request (to check or to find a path) per this interval.
#ifndef SOLARIS_ROUTE_PROBE_GAP_S
#define SOLARIS_ROUTE_PROBE_GAP_S 60
#endif

// ---- Relay -----------------------------------------------------------------
// NodeConfiguration.ttl_hops (data-model.md): default 6, range 1..16. A flood
// packet that already passed this many relays is not forwarded again.
#ifndef SOLARIS_RELAY_MAX_HOPS
#define SOLARIS_RELAY_MAX_HOPS 6
#endif
// A relay never sleeps (it has to listen), so its own reports cost little.
#ifndef SOLARIS_RELAY_HEARTBEAT_S
#define SOLARIS_RELAY_HEARTBEAT_S 60
#endif
#ifndef SOLARIS_RELAY_BATTERY_S
#define SOLARIS_RELAY_BATTERY_S 300
#endif
#ifndef SOLARIS_RELAY_NETSTAT_S
#define SOLARIS_RELAY_NETSTAT_S 300
#endif
// 1 = print one JSON line per forwarded packet (bench and range tests).
#ifndef SOLARIS_RELAY_LOG_FORWARDS
#define SOLARIS_RELAY_LOG_FORWARDS 1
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
