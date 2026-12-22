#include <Wire.h>
#include <math.h>

#define DEBUG_MODE false
static bool debugActive = true;  // Keep detailed diagnostics on through initialization.

class DebugOutput {
public:
    template <typename T>
    void print(T value) const
    {
        if (DEBUG_MODE || debugActive) Serial.print(value);
    }

    template <typename T>
    void print(T value, int format) const
    {
        if (DEBUG_MODE || debugActive) Serial.print(value, format);
    }

    template <typename T>
    void println(T value) const
    {
        if (DEBUG_MODE || debugActive) Serial.println(value);
    }

    template <typename T>
    void println(T value, int format) const
    {
        if (DEBUG_MODE || debugActive) Serial.println(value, format);
    }

    void println() const
    {
        if (DEBUG_MODE || debugActive) Serial.println();
    }
};

static const DebugOutput Debug;

static const uint8_t BME280_ADDRESS = 0x76;
static const uint8_t REG_CALIB_T_P = 0x88;
static const uint8_t REG_CALIB_H2 = 0xE1;
static const uint8_t REG_CHIP_ID = 0xD0;
static const uint8_t REG_RESET = 0xE0;
static const uint8_t REG_CTRL_HUM = 0xF2;
static const uint8_t REG_STATUS = 0xF3;
static const uint8_t REG_CTRL_MEAS = 0xF4;
static const uint8_t REG_PRESS_MSB = 0xF7;

struct Calibration {
    uint16_t t1;
    int16_t t2;
    int16_t t3;
    uint16_t p1;
    int16_t p2;
    int16_t p3;
    int16_t p4;
    int16_t p5;
    int16_t p6;
    int16_t p7;
    int16_t p8;
    int16_t p9;
    uint8_t h1;
    int16_t h2;
    uint8_t h3;
    int16_t h4;
    int16_t h5;
    int8_t h6;
};

static Calibration calib;
static bool sensorReady = false;
static unsigned long sampleNumber = 0;

static void printHex8(uint8_t value)
{
    if (value < 0x10) Debug.print('0');
    Debug.print(value, HEX);
}

static void printHex20(int32_t value)
{
    Debug.print(F("0x"));
    if (value < 0x10000) Debug.print('0');
    if (value < 0x1000) Debug.print('0');
    if (value < 0x100) Debug.print('0');
    if (value < 0x10) Debug.print('0');
    Debug.print(value, HEX);
}

static uint16_t readU16LE(const uint8_t *data)
{
    return (uint16_t)data[0] | ((uint16_t)data[1] << 8);
}

static int16_t readS16LE(const uint8_t *data)
{
    return (int16_t)readU16LE(data);
}

static int16_t signExtend12(uint16_t value)
{
    value &= 0x0FFF;
    if (value & 0x0800) value |= 0xF000;
    return (int16_t)value;
}

static bool writeRegister(uint8_t reg, uint8_t value)
{
    Debug.print(F("DEBUG: Wire.beginTransmission(address=0x76) for write register 0x"));
    printHex8(reg);
    Debug.println(F(" begin"));
    Wire.beginTransmission(BME280_ADDRESS);
    Debug.println(F("DEBUG: beginTransmission end"));

    Debug.print(F("DEBUG: Wire.write(register 0x"));
    printHex8(reg);
    Debug.println(F(") begin"));
    const size_t regWritten = Wire.write(reg);
    Debug.print(F("DEBUG: Wire.write(register) end, bytes="));
    Debug.println(regWritten);

    Debug.println(F("DEBUG: Wire.write(value) begin"));
    const size_t valueWritten = Wire.write(value);
    Debug.print(F("DEBUG: Wire.write(value) end, bytes="));
    Debug.println(valueWritten);

    Debug.println(F("DEBUG: Wire.endTransmission(STOP=true) begin"));
    const uint8_t result = Wire.endTransmission((uint8_t)true);
    Debug.print(F("DEBUG: Wire.endTransmission(STOP=true) end, result="));
    Debug.println(result);
    return regWritten == 1 && valueWritten == 1 && result == 0;
}

static bool readRegisters(uint8_t reg, uint8_t *data, uint8_t length)
{
    if (length == 0) {
        Debug.println(F("DEBUG: read rejected, length is zero"));
        return false;
    }

    Debug.print(F("DEBUG: Wire.beginTransmission(0x76) for register 0x"));
    printHex8(reg);
    Debug.println(F(" begin"));
    Wire.beginTransmission(BME280_ADDRESS);
    Debug.println(F("DEBUG: Wire.beginTransmission end"));

    Debug.print(F("DEBUG: Wire.write(register 0x"));
    printHex8(reg);
    Debug.println(F(") begin"));
    const size_t pointerBytes = Wire.write(reg);
    Debug.print(F("DEBUG: Wire.write(register) end, bytes="));
    Debug.println(pointerBytes);
    if (pointerBytes != 1) {
        Debug.println(F("DEBUG: register pointer was not queued; clear transaction with STOP"));
        Debug.println(F("DEBUG: Wire.endTransmission(STOP=true) cleanup begin"));
        const uint8_t cleanupResult = Wire.endTransmission((uint8_t)true);
        Debug.print(F("DEBUG: Wire.endTransmission(STOP=true) cleanup end, result="));
        Debug.println(cleanupResult);
        return false;
    }

    Debug.print(F("DEBUG: Wire.endTransmission(STOP=false, repeated START) for 0x"));
    printHex8(reg);
    Debug.println(F(" begin"));
    const uint8_t txResult = Wire.endTransmission((uint8_t)false);
    Debug.print(F("DEBUG: Wire.endTransmission(STOP=false) end, result="));
    Debug.println(txResult);
    if (txResult != 0) {
        Debug.println(F("DEBUG: register pointer transaction failed"));
        return false;
    }

    Debug.print(F("DEBUG: Wire.requestFrom(address=0x76, quantity="));
    Debug.print(length);
    Debug.println(F(", sendStop=true) begin"));
    const uint8_t received = Wire.requestFrom(BME280_ADDRESS, length, (uint8_t)true);
    Debug.print(F("DEBUG: Wire.requestFrom end, returned="));
    Debug.println(received);
    if (received != length) {
        Debug.println(F("DEBUG: requestFrom returned unexpected byte count"));
        return false;
    }

    for (uint8_t i = 0; i < length; ++i) {
        Debug.print(F("DEBUG: Wire.available() before byte "));
        Debug.print(i);
        Debug.println(F(" begin"));
        const int availableBytes = Wire.available();
        Debug.print(F("DEBUG: Wire.available() end, bytes="));
        Debug.println(availableBytes);
        if (availableBytes <= 0) {
            Debug.println(F("DEBUG: Wire RX buffer is empty"));
            return false;
        }

        Debug.print(F("DEBUG: Wire.read() byte "));
        Debug.print(i);
        Debug.println(F(" begin"));
        const int value = Wire.read();
        Debug.print(F("DEBUG: Wire.read() end, value="));
        Debug.println(value);
        if (value < 0) {
            Debug.println(F("DEBUG: Wire.read() returned no data"));
            return false;
        }
        data[i] = (uint8_t)value;
    }
    Debug.println(F("DEBUG: Wire register read complete"));
    return true;
}

static bool readRegister(uint8_t reg, uint8_t &value)
{
    return readRegisters(reg, &value, 1);
}

static bool loadCalibration()
{
    uint8_t tp[26];       // 0x88 through 0xA1, including dig_H1
    uint8_t humidity[7];  // 0xE1 through 0xE7

    Debug.println(F("DEBUG: calibration T/P/H1 block read begin"));
    if (!readRegisters(REG_CALIB_T_P, tp, sizeof(tp))) {
        Debug.println(F("DEBUG: calibration T/P/H1 block read FAILED"));
        return false;
    }
    Debug.println(F("DEBUG: calibration T/P/H1 block read OK"));

    Debug.println(F("DEBUG: calibration H2-H6 block read begin"));
    if (!readRegisters(REG_CALIB_H2, humidity, sizeof(humidity))) {
        Debug.println(F("DEBUG: calibration H2-H6 block read FAILED"));
        return false;
    }
    Debug.println(F("DEBUG: calibration H2-H6 block read OK"));

    calib.t1 = readU16LE(&tp[0]);
    calib.t2 = readS16LE(&tp[2]);
    calib.t3 = readS16LE(&tp[4]);
    calib.p1 = readU16LE(&tp[6]);
    calib.p2 = readS16LE(&tp[8]);
    calib.p3 = readS16LE(&tp[10]);
    calib.p4 = readS16LE(&tp[12]);
    calib.p5 = readS16LE(&tp[14]);
    calib.p6 = readS16LE(&tp[16]);
    calib.p7 = readS16LE(&tp[18]);
    calib.p8 = readS16LE(&tp[20]);
    calib.p9 = readS16LE(&tp[22]);
    calib.h1 = tp[25];

    calib.h2 = readS16LE(&humidity[0]);
    calib.h3 = humidity[2];
    calib.h4 = signExtend12(((uint16_t)humidity[3] << 4) | (humidity[4] & 0x0F));
    calib.h5 = signExtend12(((uint16_t)humidity[5] << 4) | (humidity[4] >> 4));
    calib.h6 = (int8_t)humidity[6];

    Debug.println(F("DEBUG: decoded calibration parameters:"));
    Debug.print(F("  dig_T1=")); Debug.println(calib.t1);
    Debug.print(F("  dig_T2=")); Debug.println(calib.t2);
    Debug.print(F("  dig_T3=")); Debug.println(calib.t3);
    Debug.print(F("  dig_P1=")); Debug.println(calib.p1);
    Debug.print(F("  dig_P2=")); Debug.println(calib.p2);
    Debug.print(F("  dig_P3=")); Debug.println(calib.p3);
    Debug.print(F("  dig_P4=")); Debug.println(calib.p4);
    Debug.print(F("  dig_P5=")); Debug.println(calib.p5);
    Debug.print(F("  dig_P6=")); Debug.println(calib.p6);
    Debug.print(F("  dig_P7=")); Debug.println(calib.p7);
    Debug.print(F("  dig_P8=")); Debug.println(calib.p8);
    Debug.print(F("  dig_P9=")); Debug.println(calib.p9);
    Debug.print(F("  dig_H1=")); Debug.println(calib.h1);
    Debug.print(F("  dig_H2=")); Debug.println(calib.h2);
    Debug.print(F("  dig_H3=")); Debug.println(calib.h3);
    Debug.print(F("  dig_H4=")); Debug.println(calib.h4);
    Debug.print(F("  dig_H5=")); Debug.println(calib.h5);
    Debug.print(F("  dig_H6=")); Debug.println(calib.h6);

    if (calib.t1 == 0 || calib.p1 == 0) {
        Debug.println(F("DEBUG: calibration FAILED validation (T1 or P1 is zero)"));
        return false;
    }
    Debug.println(F("DEBUG: calibration parameters decoded and validated OK"));
    return true;
}

static bool initializeSensor()
{
    Debug.println(F("DEBUG: initialization step 1/5 - verify Chip ID once"));
    uint8_t chipId = 0;
    Debug.println(F("DEBUG: Chip ID read begin"));
    if (!readRegister(REG_CHIP_ID, chipId)) {
        Serial.println(F("ERROR: Chip ID register read failed"));
        return false;
    }
    Debug.print(F("DEBUG: Chip ID read end, value=0x"));
    printHex8(chipId);
    Debug.println();
    if (chipId != 0x60) {
        Serial.print(F("ERROR: expected BME280 Chip ID 0x60; actual ID is 0x"));
        printHex8(chipId);
        Serial.println();
        return false;
    }
    Debug.println(F("DEBUG: Chip ID is 0x60 (BME280)"));

    Debug.println(F("DEBUG: initialization step 2/5 - soft reset begin"));
    if (!writeRegister(REG_RESET, 0xB6)) {
        Serial.println(F("ERROR: soft reset I2C write failed"));
        return false;
    }
    Debug.println(F("DEBUG: soft reset write OK; wait for calibration copy"));
    delay(10);

    Debug.println(F("DEBUG: initialization step 3/5 - wait for im_update to clear"));
    uint8_t status = 0;
    const unsigned long start = millis();
    do {
        Debug.println(F("DEBUG: read status register before checking im_update"));
        if (!readRegister(REG_STATUS, status)) {
            Serial.println(F("ERROR: status register read failed"));
            return false;
        }
        Debug.print(F("DEBUG: status=0x"));
        printHex8(status);
        Debug.println();
        if ((status & 0x01) == 0) break;
        delay(2);
    } while (millis() - start < 200);
    if (status & 0x01) {
        Serial.println(F("ERROR: calibration copy timed out"));
        return false;
    }
    Debug.println(F("DEBUG: im_update cleared"));

    Debug.println(F("DEBUG: initialization step 4/5 - read calibration parameters"));
    if (!loadCalibration()) {
        Serial.println(F("ERROR: calibration read/validation failed"));
        return false;
    }

    Debug.println(F("DEBUG: initialization step 5/5 - configure humidity oversampling x1"));
    if (!writeRegister(REG_CTRL_HUM, 0x01)) {
        Serial.println(F("ERROR: CTRL_HUM write failed"));
        return false;
    }
    Debug.println(F("DEBUG: BME280 initialization complete"));
    return true;
}

static bool acquireRaw(int32_t &adcPressure, int32_t &adcTemperature, uint16_t &adcHumidity)
{
    // Temperature x1, pressure x1, forced mode. Humidity setting is latched
    // when ctrl_meas is written, as required by the BME280 datasheet.
    Debug.println(F("DEBUG: measurement step 1 - trigger forced conversion"));
    if (!writeRegister(REG_CTRL_MEAS, 0x25)) {
        Serial.println(F("ERROR: CTRL_MEAS write failed"));
        return false;
    }

    Debug.println(F("DEBUG: measurement step 2 - wait for measuring bit to clear"));
    const unsigned long start = millis();
    uint8_t status = 0;
    do {
        Debug.println(F("DEBUG: status read before measuring-bit check"));
        if (!readRegister(REG_STATUS, status)) {
            Serial.println(F("ERROR: status read failed during measurement"));
            return false;
        }
        Debug.print(F("DEBUG: measuring status=0x"));
        printHex8(status);
        Debug.println();
        if ((status & 0x08) == 0) break;
        delay(2);
    } while (millis() - start < 200);
    if (status & 0x08) {
        Serial.println(F("ERROR: measurement conversion timed out"));
        return false;
    }
    Debug.println(F("DEBUG: conversion complete"));

    uint8_t raw[8];
    Debug.println(F("DEBUG: measurement step 3 - read raw registers 0xF7 through 0xFE"));
    if (!readRegisters(REG_PRESS_MSB, raw, sizeof(raw))) {
        Serial.println(F("ERROR: raw measurement register read failed"));
        return false;
    }

    adcPressure = ((int32_t)raw[0] << 12) | ((int32_t)raw[1] << 4) | (raw[2] >> 4);
    adcTemperature = ((int32_t)raw[3] << 12) | ((int32_t)raw[4] << 4) | (raw[5] >> 4);
    adcHumidity = ((uint16_t)raw[6] << 8) | raw[7];

    Debug.print(F("DEBUG: raw pressure ADC=")); printHex20(adcPressure);
    Debug.print(F(" (")); Debug.print(adcPressure); Debug.println(')');
    Debug.print(F("DEBUG: raw temperature ADC=")); printHex20(adcTemperature);
    Debug.print(F(" (")); Debug.print(adcTemperature); Debug.println(')');
    Debug.print(F("DEBUG: raw humidity ADC=0x")); printHex8((uint8_t)(adcHumidity >> 8));
    printHex8((uint8_t)adcHumidity);
    Debug.print(F(" (")); Debug.print(adcHumidity); Debug.println(')');

    // Bosch reserves 0x80000 as the invalid pressure/temperature ADC value.
    if (adcPressure == 0x80000 || adcTemperature == 0x80000) {
        Serial.println(F("ERROR: pressure or temperature ADC has invalid sentinel 0x80000"));
        return false;
    }
    Debug.println(F("DEBUG: raw pressure/temperature/humidity read OK"));
    return true;
}

static bool compensate(int32_t adcPressure, int32_t adcTemperature, uint16_t adcHumidity,
                       float &temperatureC, float &humidityRH, float &pressureHpa)
{
    Debug.println(F("DEBUG: compensation begin (Bosch T/P/H equations)"));

    int32_t var1 = ((((adcTemperature >> 3) - ((int32_t)calib.t1 << 1))) * calib.t2) >> 11;
    int32_t var2 = (((((adcTemperature >> 4) - (int32_t)calib.t1) *
                       ((adcTemperature >> 4) - (int32_t)calib.t1)) >> 12) * calib.t3) >> 14;
    const int32_t tFine = var1 + var2;
    const int32_t temperatureHundredths = (tFine * 5 + 128) >> 8;
    temperatureC = temperatureHundredths / 100.0f;
    Debug.print(F("DEBUG: temperature compensation OK, t_fine="));
    Debug.print(tFine);
    Debug.print(F(", value="));
    Debug.println(temperatureC, 2);

    int64_t pVar1 = (int64_t)tFine - 128000;
    int64_t pVar2 = pVar1 * pVar1 * calib.p6;
    pVar2 += (pVar1 * calib.p5) << 17;
    pVar2 += (int64_t)calib.p4 << 35;
    pVar1 = ((pVar1 * pVar1 * calib.p3) >> 8) + ((pVar1 * calib.p2) << 12);
    pVar1 = (((((int64_t)1) << 47) + pVar1) * calib.p1) >> 33;
    if (pVar1 == 0) {
        Serial.println(F("ERROR: pressure compensation divisor is zero"));
        return false;
    }

    int64_t p = 1048576 - adcPressure;
    p = (((p << 31) - pVar2) * 3125) / pVar1;
    pVar1 = ((int64_t)calib.p9 * (p >> 13) * (p >> 13)) >> 25;
    pVar2 = ((int64_t)calib.p8 * p) >> 19;
    p = ((p + pVar1 + pVar2) >> 8) + ((int64_t)calib.p7 << 4);
    const float pressurePa = (float)p / 256.0f;
    pressureHpa = pressurePa / 100.0f;
    Debug.print(F("DEBUG: pressure compensation OK, value="));
    Debug.println(pressureHpa, 2);

    float hVar = (float)tFine - 76800.0f;
    float h = ((float)adcHumidity -
               ((float)calib.h4 * 64.0f + ((float)calib.h5 / 16384.0f) * hVar)) *
              ((float)calib.h2 / 65536.0f) *
              (1.0f + ((float)calib.h3 / 67108864.0f) * hVar) *
              (1.0f + ((float)calib.h6 / 67108864.0f) * hVar *
               (1.0f + ((float)calib.h3 / 67108864.0f) * hVar));
    h *= 1.0f - ((float)calib.h1 * h / 524288.0f);
    if (h < 0.0f) h = 0.0f;
    if (h > 100.0f) h = 100.0f;
    humidityRH = h;
    Debug.print(F("DEBUG: humidity compensation OK, value="));
    Debug.println(humidityRH, 2);

    const bool valid = temperatureC >= -40.0f && temperatureC <= 85.0f &&
                       humidityRH >= 0.0f && humidityRH <= 100.0f &&
                       pressureHpa >= 300.0f && pressureHpa <= 1100.0f &&
                       isfinite(temperatureC) && isfinite(humidityRH) && isfinite(pressureHpa);
    Debug.print(F("DEBUG: compensated-value validation: "));
    Debug.println(valid ? F("OK") : F("FAILED (out of range or non-finite)"));
    return valid;
}

static void printTwoDigits(uint8_t value)
{
    if (value < 10) Serial.print('0');
    Serial.print(value);
}

static void printUptimeField()
{
    const uint32_t totalSeconds = millis() / 1000UL;
    const uint16_t hours = (totalSeconds / 3600UL) % 10000UL;
    const uint8_t minutes = (totalSeconds / 60UL) % 60UL;
    const uint8_t seconds = totalSeconds % 60UL;

    if (hours < 1000) Serial.print('0');
    if (hours < 100) Serial.print('0');
    if (hours < 10) Serial.print('0');
    Serial.print(hours);
    Serial.print(':');
    printTwoDigits(minutes);
    Serial.print(':');
    printTwoDigits(seconds);
}

static void printFloatField(float value, uint8_t width)
{
    const float magnitude = fabsf(value);
    const uint32_t roundedHundredths = (uint32_t)(magnitude * 100.0f + 0.5f);
    uint32_t whole = roundedHundredths / 100UL;
    uint8_t digits = 1;
    while (whole >= 10UL) {
        whole /= 10UL;
        ++digits;
    }
    const uint8_t valueWidth = digits + 3 + (value < 0.0f ? 1 : 0);
    for (uint8_t i = valueWidth; i < width; ++i) Serial.print(' ');
    Serial.print(value, 2);
}

static void printTableHeader()
{
    Serial.println(F("Uptime      Temp (C)  RH (%)    Pressure hPa"));
}

static void printReading(float temperatureC, float humidityRH, float pressureHpa)
{
    printUptimeField();
    Serial.print(F("  "));
    printFloatField(temperatureC, 8);
    Serial.print(F("  "));
    printFloatField(humidityRH, 8);
    Serial.print(F("  "));
    printFloatField(pressureHpa, 12);
    Serial.println();
}

void setup()
{
    Serial.begin(115200);
    Debug.println();
    Debug.println(F("DEBUG: setup begin"));
    Debug.println(F("BME280 text diagnostic: address 0x76, SDA=12, SCL=13, 115200 baud"));

    Debug.println(F("DEBUG: Wire.begin() begin"));
    Wire.begin();
    Debug.println(F("DEBUG: Wire.begin() returned"));
    Debug.println(F("DEBUG: Wire.setClock(100000) begin"));
    Wire.setClock(100000);
    Debug.println(F("DEBUG: Wire.setClock(100000) returned"));

    delay(250);
    Debug.println(F("DEBUG: sensor initialization begin"));
    sensorReady = initializeSensor();
    if (!sensorReady) {
        Serial.println(F("ERROR: sensor initialization failed; see the last DEBUG step above"));
    } else {
        Serial.println(F("BME280 initialization successful (Chip ID 0x60)."));
        printTableHeader();
        debugActive = false;
    }
}

void loop()
{
    ++sampleNumber;
    Debug.println();
    Debug.print(F("DEBUG: sample "));
    Debug.print(sampleNumber);
    Debug.println(F(" begin"));

    if (!sensorReady) {
        delay(2000);
        return;
    }

    const unsigned long sampleStart = millis();
    int32_t adcPressure = 0;
    int32_t adcTemperature = 0;
    uint16_t adcHumidity = 0;
    float temperatureC = 0.0f;
    float humidityRH = 0.0f;
    float pressureHpa = 0.0f;

    if (!acquireRaw(adcPressure, adcTemperature, adcHumidity)) {
        Serial.println(F("ERROR: raw measurement acquisition failed; no values printed"));
    } else if (!compensate(adcPressure, adcTemperature, adcHumidity,
                           temperatureC, humidityRH, pressureHpa)) {
        Serial.println(F("ERROR: compensation/validation failed; no values printed"));
    } else {
        printReading(temperatureC, humidityRH, pressureHpa);
    }

    const unsigned long elapsed = millis() - sampleStart;
    if (elapsed < 2000) delay(2000 - elapsed);
}
