#include "board_power.h"

#include <Arduino.h>
#include <Wire.h>
#include <XPowersLib.h>
#include <driver/gpio.h>
#include <esp_sleep.h>

namespace edge_board {

// T-Beam Supreme PMU bus (MeshCore TBeamBoard.h: PIN_BOARD_SDA1 / PIN_BOARD_SCL1).
static const int kPmuSda = 42;
static const int kPmuScl = 41;
static const uint16_t kRailMv = 3300;
static const int kGpsEnablePin = 7;  // MeshCore variant: PIN_GPS_EN

static XPowersAXP2101 pmu;
static bool pmu_ok = false;

bool beginPower() {
  pmu_ok = pmu.begin(Wire1, AXP2101_SLAVE_ADDRESS, kPmuSda, kPmuScl);
  if (!pmu_ok) return false;

  pmu.enableBattDetection();
  pmu.enableBattVoltageMeasure();
  pmu.enableVbusVoltageMeasure();
  pmu.enableTemperatureMeasure();

  // Backup supply for the GPS (and RTC): the AXP2101 charges the board's button
  // cell. With it the receiver keeps its orbit data through a power cut and gets
  // a fix in seconds instead of a cold start. MeshCore's TBeamBoard switches it
  // off, and the PMU keeps that setting while it has power (SCRUM-42).
  pmu.setButtonBatteryChargeVoltage(3100);
  pmu.enableButtonBatteryCharge();

  // Unused on an Edge node. Each one left on adds to the sleep current, which
  // decides battery life (edge/docs/energy-budget.md).
  pmu.disableALDO2();  // magnetometer
  pmu.disableBLDO1();  // SD card
  pmu.disableBLDO2();  // header pins
  pmu.disableDC4();    // header pins
  pmu.disableDC5();    // header pins
  return true;
}

void setSensorRail(bool on) {
  if (!pmu_ok) return;
  if (on) {
    pmu.setALDO1Voltage(kRailMv);
    pmu.enableALDO1();
    delay(5);  // let the rail settle before the sensor is probed
  } else {
    pmu.disableALDO1();
  }
}

void setRadioRail(bool on) {
  if (!pmu_ok) return;
  if (on) {
    pmu.setALDO3Voltage(kRailMv);
    pmu.enableALDO3();
    delay(10);  // let the SX1262 power up before radio_init() talks to it
  } else {
    pmu.disableALDO3();
  }
}

void setGpsPower(bool on) {
  gpio_hold_dis((gpio_num_t)kGpsEnablePin);
  pinMode(kGpsEnablePin, OUTPUT);
  digitalWrite(kGpsEnablePin, on ? HIGH : LOW);
  gpio_hold_en((gpio_num_t)kGpsEnablePin);  // keep the level through deep sleep
  gpio_deep_sleep_hold_en();
  if (!pmu_ok) return;
  if (on) {
    pmu.setALDO4Voltage(kRailMv);
    pmu.enableALDO4();
  } else {
    pmu.disableALDO4();
  }
}

solaris::edge::BatteryReading readBattery() {
  solaris::edge::BatteryReading b = {false, false, 0, 0};
  if (!pmu_ok) return b;
  b.present = pmu.isBatteryConnect();
  if (!b.present) return b;
  b.charging = pmu.isCharging();
  b.mv = pmu.getBattVoltage();
  int pct = pmu.getBatteryPercent();
  b.percent = pct < 0 ? 0 : (pct > 100 ? 100 : (uint8_t)pct);
  return b;
}

void setMotionRail(bool on) {
  if (!pmu_ok) return;
  if (on) {
    pmu.setALDO2Voltage(kRailMv);
    pmu.enableALDO2();
    pmu.setBLDO1Voltage(kRailMv);
    pmu.enableBLDO1();
    delay(50);  // QMC6310 and QMI8658 power-up time, with margin
  } else {
    pmu.disableALDO2();
    pmu.disableBLDO1();
  }
}

void setSensorRails(bool on) {
  setSensorRail(on);
  setMotionRail(on);
  if (!pmu_ok) return;
  if (on) {
    pmu.setBLDO2Voltage(kRailMv);
    pmu.enableBLDO2();
  } else {
    pmu.disableBLDO2();
  }
}

BoardSensors readBoardSensors() {
  BoardSensors s = {pmu_ok, 0, 0, NAN};
  if (!pmu_ok) return s;
  if (pmu.isBatteryConnect()) s.battery_mv = pmu.getBattVoltage();
  if (pmu.isVbusIn()) s.vbus_mv = pmu.getVbusVoltage();
  s.pmu_temp_c = pmu.getTemperature();
  return s;
}

bool usbPowered() {
  return pmu_ok && pmu.isVbusIn();
}

void setIdentifyLed(bool on) {
  if (!pmu_ok) return;
  pmu.setChargingLedMode(on ? XPOWERS_CHG_LED_BLINK_4HZ : XPOWERS_CHG_LED_CTRL_CHG);
}

void deepSleep(uint64_t sleep_us) {
  setIdentifyLed(false);  // the PMU stays powered in deep sleep, so would its LED
  setSensorRails(false);
  setRadioRail(false);
  Serial.flush();
  esp_sleep_enable_timer_wakeup(sleep_us);
  esp_deep_sleep_start();
}

}  // namespace edge_board
