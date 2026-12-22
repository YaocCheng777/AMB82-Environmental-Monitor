#include <Wire.h>

static const uint8_t SENSOR_ADDR_BME = 0x76;
static const uint8_t SENSOR_ADDR_ALT = 0x77;
static const uint8_t REG_CHIP_ID = 0xD0;
static const uint8_t EXPECTED_CHIP_ID = 0x60;
static const uint8_t ID_SAMPLE_COUNT = 10;

static bool readRegisters(uint8_t address, uint8_t reg, uint8_t *data, uint8_t length)
{
    if (length == 0) return false;

    Wire.beginTransmission(address);
    if (Wire.write(reg) != 1) {
        Wire.endTransmission((uint8_t)true);
        return false;
    }
    if (Wire.endTransmission((uint8_t)false) != 0) return false;

    const uint8_t received = Wire.requestFrom(address, length, (uint8_t)true);
    if (received != length) return false;

    for (uint8_t i = 0; i < length; ++i) {
        if (Wire.available() <= 0) return false;
        const int value = Wire.read();
        if (value < 0) return false;
        data[i] = (uint8_t)value;
    }
    return true;
}

static bool readChipId(uint8_t address, uint8_t &chipId)
{
    return readRegisters(address, REG_CHIP_ID, &chipId, 1);
}

static void checkAddress(uint8_t address)
{
    uint8_t firstId = 0;
    uint8_t sample = 0;

    Serial.print(F("Checking 0x"));
    if (address < 0x10) Serial.print('0');
    Serial.println(address, HEX);

    if (!readChipId(address, firstId)) {
        Serial.println(F("  Register 0xD0 read failed; no ACK-confirmed ID."));
        return;
    }

    bool stable = true;
    for (uint8_t i = 1; i < ID_SAMPLE_COUNT; ++i) {
        delay(10);
        if (!readChipId(address, sample) || sample != firstId) {
            stable = false;
            break;
        }
    }

    Serial.print(F("  Chip ID 0xD0: 0x"));
    if (firstId < 0x10) Serial.print('0');
    Serial.println(firstId, HEX);

    if (!stable) {
        Serial.println(F("  ID did not remain readable and identical for all 10 reads."));
    } else if (firstId == EXPECTED_CHIP_ID) {
        Serial.println(F("  Stable BME280 ID (0x60), confirmed by 10 reads."));
    } else if (firstId == 0x58) {
        Serial.println(F("  Stable BMP280 ID (0x58); this device has no humidity sensor."));
    } else {
        Serial.println(F("  Stable response, but not a recognized BME280/BMP280 ID."));
    }
}

void setup()
{
    Serial.begin(115200);
    Wire.begin();  // AMB82-MINI Wire defaults: SDA=12, SCL=13
    Wire.setClock(100000);
    delay(250);

    Serial.println();
    Serial.println(F("AMB82-MINI Bosch sensor ID check"));
    Serial.println(F("Using Wire register-pointer write, repeated START, requestFrom and read."));
}

void loop()
{
    Serial.println();
    Serial.println(F("Checking the two Bosch BME/BMP address options..."));
    checkAddress(SENSOR_ADDR_BME);
    checkAddress(SENSOR_ADDR_ALT);
    Serial.println(F("Check complete; repeating in 5 seconds."));
    delay(5000);
}
