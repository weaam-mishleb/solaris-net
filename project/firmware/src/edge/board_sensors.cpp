#include "board_sensors.h"

#include <Arduino.h>
#include <SPI.h>
#include <Wire.h>
#include <math.h>
#include <string.h>

#include "board_power.h"
#include "solaris/edge/onboard.h"

using solaris::edge::Measurement;
using namespace solaris::proto;

static void put(Measurement& m, uint8_t id, uint8_t type, double value, bool ok) {
  m.sensor_id = id;
  m.sensor_type = type;
  m.ok = ok && !isnan(value);
  m.value = value;
}

// ---- AXP2101 and ESP32-S3 ----------------------------------------------------------

bool BoardSensor::begin() { return edge_board::readBoardSensors().pmu_ok; }

size_t BoardSensor::read(Measurement* out, size_t cap) {
  if (cap < 4) return 0;
  edge_board::BoardSensors b = edge_board::readBoardSensors();
  put(out[0], kIdBattery, SENSOR_VOLTAGE, b.battery_mv / 1000.0, b.pmu_ok);
  put(out[1], kIdUsb, SENSOR_VOLTAGE, b.vbus_mv / 1000.0, b.pmu_ok);
  put(out[2], kIdPmuTemp, SENSOR_TEMPERATURE, b.pmu_temp_c, b.pmu_ok);
  put(out[3], kIdMcuTemp, SENSOR_TEMPERATURE, temperatureRead(), true);
  return 4;
}

// ---- QMI8658 IMU -------------------------------------------------------------------
// LilyGO's pinout puts it on the SD card's SPI bus: SCK 36, MISO 37, MOSI 35, CS 34
// (MeshCore TBeamBoard.h agrees), SD card CS 47. The LoRa radio uses the HSPI bus,
// so the IMU takes FSPI.
//
// In the field tests (26.11-30.11) WHO_AM_I never answered on any board (SCRUM-41)
// while the magnetometer on ALDO2 did. MeshCore and LilyGO's own firmware keep every
// PMU rail on, BLDO2 and DCDC4/5 included; this firmware switched those off, so the
// IMU's supply is the first suspect: the demo build now keeps the same rails on
// (board_power setSensorRails). And in case the chip is wired another way on some
// board revisions, begin() tries SPI mode 0, SPI mode 3, then I2C 0x6B and 0x6A on
// Wire. probe() says what each attempt read, for the "sensors" command.

static const int kImuSck = 36, kImuMiso = 37, kImuMosi = 35, kImuCs = 34, kSdCs = 47;
static SPIClass imu_spi(FSPI);

enum ImuBus { IMU_NONE = 0, IMU_SPI_MODE0, IMU_SPI_MODE3, IMU_I2C };
static ImuBus imu_bus = IMU_NONE;
static uint8_t imu_i2c_address = 0x6B;
static const uint8_t kImuI2cAddresses[] = {0x6B, 0x6A};

// Registers (QMI8658 datasheet)
static const uint8_t kWhoAmI = 0x00, kWhoAmIValue = 0x05;
static const uint8_t kCtrl1 = 0x02, kCtrl2 = 0x03, kCtrl3 = 0x04, kCtrl5 = 0x06, kCtrl7 = 0x08;
static const uint8_t kStatus0 = 0x2E, kTempL = 0x33;

static bool i2cWriteReg(uint8_t address, uint8_t reg, uint8_t value) {
  Wire.beginTransmission(address);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission() == 0;
}

static bool i2cReadRegs(uint8_t address, uint8_t reg, uint8_t* buf, size_t n) {
  Wire.beginTransmission(address);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom((int)address, (int)n) != (int)n) return false;
  for (size_t i = 0; i < n; i++) buf[i] = Wire.read();
  return true;
}

static SPISettings imuSpiSettings() {
  return SPISettings(1000000, MSBFIRST, imu_bus == IMU_SPI_MODE3 ? SPI_MODE3 : SPI_MODE0);
}

static void imuWrite(uint8_t reg, uint8_t value) {
  if (imu_bus == IMU_I2C) {
    i2cWriteReg(imu_i2c_address, reg, value);
    return;
  }
  imu_spi.beginTransaction(imuSpiSettings());
  digitalWrite(kImuCs, LOW);
  imu_spi.transfer(reg & 0x7F);
  imu_spi.transfer(value);
  digitalWrite(kImuCs, HIGH);
  imu_spi.endTransaction();
}

static bool imuRead(uint8_t reg, uint8_t* buf, size_t n) {
  if (imu_bus == IMU_I2C) return i2cReadRegs(imu_i2c_address, reg, buf, n);
  imu_spi.beginTransaction(imuSpiSettings());
  digitalWrite(kImuCs, LOW);
  imu_spi.transfer(reg | 0x80);
  for (size_t i = 0; i < n; i++) buf[i] = imu_spi.transfer(0x00);
  digitalWrite(kImuCs, HIGH);
  imu_spi.endTransaction();
  return true;
}

static int16_t le16(const uint8_t* p) { return (int16_t)(p[0] | (p[1] << 8)); }

// WHO_AM_I on the current bus, a few tries (the first transactions after the
// rail comes up can read 0). Returns what was read last; kNoAnswer if I2C got no ACK.
static const uint8_t kNoAnswer = 0xEE;
static uint8_t imuWhoAmI() {
  uint8_t id = kNoAnswer;
  for (int attempt = 0; attempt < 3; attempt++) {
    if (attempt > 0) delay(10);
    uint8_t v = 0;
    id = imuRead(kWhoAmI, &v, 1) ? v : kNoAnswer;
    if (id == kWhoAmIValue) break;
  }
  return id;
}

bool Qmi8658Sensor::begin() {
  static bool spi_started = false;
  pinMode(kSdCs, OUTPUT);
  digitalWrite(kSdCs, HIGH);  // keep the SD card off the bus
  pinMode(kImuCs, OUTPUT);
  digitalWrite(kImuCs, HIGH);
  if (!spi_started) {
    imu_spi.begin(kImuSck, kImuMiso, kImuMosi, kImuCs);
    spi_started = true;
  }
  Wire.begin(PIN_BOARD_SDA, PIN_BOARD_SCL);

  memset(probe_, kNoAnswer, sizeof(probe_));
  found_ = false;
  imu_bus = IMU_SPI_MODE0;
  probe_[0] = imuWhoAmI();
  found_ = probe_[0] == kWhoAmIValue;
  if (!found_) {
    imu_bus = IMU_SPI_MODE3;
    probe_[1] = imuWhoAmI();
    found_ = probe_[1] == kWhoAmIValue;
  }
  for (size_t a = 0; a < sizeof(kImuI2cAddresses) && !found_; a++) {
    imu_bus = IMU_I2C;
    imu_i2c_address = kImuI2cAddresses[a];
    probe_[2 + a] = imuWhoAmI();
    found_ = probe_[2 + a] == kWhoAmIValue;
  }
  if (!found_) {
    imu_bus = IMU_NONE;
    return false;
  }
  imuWrite(kCtrl1, 0x40);  // 4-wire SPI, address auto-increment, little-endian
  imuWrite(kCtrl2, 0x26);  // accelerometer +-8 g, 117 Hz
  imuWrite(kCtrl3, 0x56);  // gyroscope +-512 deg/s, 117 Hz
  imuWrite(kCtrl5, 0x00);  // no low-pass filter
  imuWrite(kCtrl7, 0x03);  // accelerometer and gyroscope on
  return true;
}

const char* Qmi8658Sensor::bus() const {
  switch (imu_bus) {
    case IMU_SPI_MODE0: return "spi0";
    case IMU_SPI_MODE3: return "spi3";
    case IMU_I2C: return imu_i2c_address == 0x6A ? "i2c_6a" : "i2c_6b";
    default: return "none";
  }
}

size_t Qmi8658Sensor::read(Measurement* out, size_t cap) {
  if (cap < 8) return 0;
  uint8_t d[14];
  bool ok = found_;
  if (ok) {
    // Gyroscope start-up (~60 ms) is the slow part. Wait for both data-ready
    // bits, but read anyway after 200 ms: the output registers are updated
    // continuously, and STATUS0 behaves differently between chip revisions.
    uint32_t start = millis();
    uint8_t status = 0;
    do {
      delay(5);
      imuRead(kStatus0, &status, 1);
    } while ((status & 0x03) != 0x03 && millis() - start < 200);
    imuRead(kTempL, d, sizeof(d));  // TEMP_L .. GZ_H
    imuWrite(kCtrl7, 0x00);         // both off until the next wake-up
    // Gravity is always there: all-zero acceleration means no data, not a reading.
    ok = (d[2] | d[3] | d[4] | d[5] | d[6] | d[7]) != 0;
  }
  double ax = ok ? le16(d + 2) / solaris::edge::kImuAccelLsbPerG : NAN;
  double ay = ok ? le16(d + 4) / solaris::edge::kImuAccelLsbPerG : NAN;
  double az = ok ? le16(d + 6) / solaris::edge::kImuAccelLsbPerG : NAN;
  put(out[0], kIdAccelX, SENSOR_ACCELERATION, ax, ok);
  put(out[1], kIdAccelY, SENSOR_ACCELERATION, ay, ok);
  put(out[2], kIdAccelZ, SENSOR_ACCELERATION, az, ok);
  put(out[3], kIdGyroX, SENSOR_ANGULAR_RATE, ok ? le16(d + 8) / solaris::edge::kImuGyroLsbPerDps : NAN, ok);
  put(out[4], kIdGyroY, SENSOR_ANGULAR_RATE, ok ? le16(d + 10) / solaris::edge::kImuGyroLsbPerDps : NAN, ok);
  put(out[5], kIdGyroZ, SENSOR_ANGULAR_RATE, ok ? le16(d + 12) / solaris::edge::kImuGyroLsbPerDps : NAN, ok);
  put(out[6], kIdTilt, SENSOR_TILT, ok ? solaris::edge::tiltDeg(ax, ay, az) : NAN, ok);
  put(out[7], kIdTemp, SENSOR_TEMPERATURE, ok ? solaris::edge::imuTemperatureC(d[0], d[1]) : NAN, ok);
  return 8;
}

// ---- QMC6310 magnetometer on I2C ------------------------------------------------------
// On Wire (GPIO 17/18) with the BME280, address 0x1C, powered from ALDO2.

// QMC6310U is 0x1C (MeshCore's Supreme variant); the QMC6310N variant is 0x3C.
static const uint8_t kMagAddresses[] = {0x1C, 0x3C};
static uint8_t mag_address = 0x1C;  // the one that answered
static const uint8_t kMagChipId = 0x00, kMagChipIdValue = 0x80;
static const uint8_t kMagData = 0x01, kMagStatus = 0x09, kMagCtrl1 = 0x0A, kMagCtrl2 = 0x0B, kMagSign = 0x29;

static bool magWrite(uint8_t reg, uint8_t value) { return i2cWriteReg(mag_address, reg, value); }

static bool magRead(uint8_t reg, uint8_t* buf, size_t n) { return i2cReadRegs(mag_address, reg, buf, n); }

bool Qmc6310Sensor::begin() {
  Wire.begin(PIN_BOARD_SDA, PIN_BOARD_SCL);
  found_ = false;
  for (size_t a = 0; a < sizeof(kMagAddresses) && !found_; a++) {
    mag_address = kMagAddresses[a];
    uint8_t id = 0;
    found_ = magRead(kMagChipId, &id, 1) && id == kMagChipIdValue;
  }
  if (!found_) return false;
  // Datasheet start-up: axis signs, set/reset on with the 8 gauss range, then
  // continuous mode at 200 Hz.
  found_ = magWrite(kMagSign, 0x06) && magWrite(kMagCtrl2, 0x08) && magWrite(kMagCtrl1, 0xCF);
  return found_;
}

size_t Qmc6310Sensor::read(Measurement* out, size_t cap) {
  if (cap < 4) return 0;
  uint8_t d[6];
  bool ok = found_;
  if (ok) {
    uint32_t start = millis();
    uint8_t status = 0;
    do {
      delay(5);
      if (!magRead(kMagStatus, &status, 1)) status = 0;
    } while (!(status & 0x01) && millis() - start < 100);
    ok = magRead(kMagData, d, sizeof(d));
    magWrite(kMagCtrl1, 0x00);  // suspend until the next wake-up
    // The Earth's field is never exactly zero on all three axes.
    ok = ok && (d[0] | d[1] | d[2] | d[3] | d[4] | d[5]) != 0;
  }
  double mx = ok ? le16(d) / solaris::edge::kMagLsbPerUt : NAN;
  double my = ok ? le16(d + 2) / solaris::edge::kMagLsbPerUt : NAN;
  double mz = ok ? le16(d + 4) / solaris::edge::kMagLsbPerUt : NAN;
  put(out[0], kIdMagX, SENSOR_MAGNETIC_FIELD, mx, ok);
  put(out[1], kIdMagY, SENSOR_MAGNETIC_FIELD, my, ok);
  put(out[2], kIdMagZ, SENSOR_MAGNETIC_FIELD, mz, ok);
  put(out[3], kIdHeading, SENSOR_HEADING, ok ? solaris::edge::headingDeg(mx, my) : NAN, ok);
  return 4;
}
