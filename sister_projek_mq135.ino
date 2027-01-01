#include <Arduino.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#include <Preferences.h>
#include <FS.h>
#include <LittleFS.h>
#include <time.h>
#include <math.h>
#include "DHT.h"
#include "secrets.h"

// Pin sesuai rangkaian ESP-WROOM-32 Node 2
#define DHTPIN     23       // D23 -> OUT DHT22
#define DHTTYPE    DHT22
#define MQ135_PIN  34       // D34 (ADC1_CH6) -> titik tengah R1/R2 10k+10k
#define LED_MERAH  25       // D25 -> resistor -> kaki panjang LED Merah
#define LED_KUNING 26       // D26 -> resistor -> kaki panjang LED Kuning
#define LED_HIJAU  27       // D27 -> resistor -> kaki panjang LED Hijau

// Identitas perangkat (lokasi dikelola lewat NVS Preferences)
static const char* NODE_ID   = "node2-rkoleksi";
static const char* CLIENT_ID = "node2-rkoleksi-esp32";

// Nilai awal lokasi jika NVS masih kosong
static const char* DEFAULT_GEDUNG = "perpus";
static const char* DEFAULT_LANTAI = "lt2";
static const char* DEFAULT_RUANG  = "rkoleksi";

// Parameter rangkaian MQ-135 & kurva CO2 (GeorgK/MQ135)
const float VCC_MQ        = 5.0f;         // ganti 4.7f kalau VIN terukur 4.7V dari USB
const float DIVIDER_RATIO = 2.0f;         // (R1 + R2) / R2 = (10k + 10k) / 10k
const float RLOAD_KOHM    = 10.0f;        // rasio Rs/R0 tetap sama selama konstanta ini nggak berubah
const float MQ135_PARA    = 116.6020682f;
const float MQ135_PARB    = 2.769034857f;
const float ATMOCO2       = 420.0f;       // estimasi CO2 udara luar saat kalibrasi
const float RZERO_CAL     = 63.54f;       // placeholder! ganti dengan R0_cal dari udara luar bersih

// Ambang status LED (ppm) + hysteresis
#define BATAS_WASPADA  800
#define BATAS_BAHAYA   1000
#define HYSTERESIS     50

// Parameter filter & store-and-forward
#define FILTER_WINDOW  5    // moving average 5 sampel
#define SF_CAP         30   // kapasitas ring buffer (30 menit data 1-menitan)
static const char* SF_QUEUE_FILE = "/sf_queue_n2.bin";
static const char* SF_QUEUE_TEMP = "/sf_queue_n2.tmp";
static const uint32_t SF_MAGIC   = 0x53465132UL;

// Interval waktu (ms)
const unsigned long WARMUP_MS           = 180000UL; // 3 menit pemanasan singkat sebelum kirim data
const unsigned long SAMPLE_INTERVAL_MS  = 2000UL;   // interval minimal DHT22
const unsigned long PUBLISH_INTERVAL_MS = 60000UL;  // kirim agregasi 1 menit
const unsigned long FLUSH_INTERVAL_MS   = 1000UL;   // jeda kirim ulang antrean
const unsigned long WIFI_RETRY_MS       = 10000UL;
const unsigned long MQTT_RETRY_MS       = 5000UL;
const int ADC_SAMPLES                   = 16;

// Sertifikat Root CA DigiCert Global Root G2 (sama persis dengan ca.crt)
static const char ROOT_CA[] PROGMEM =
"-----BEGIN CERTIFICATE-----\n"
"MIIDjjCCAnagAwIBAgIQAzrx5qcRqaC7KGSxHQn65TANBgkqhkiG9w0BAQsFADBh\n"
"MQswCQYDVQQGEwJVUzEVMBMGA1UEChMMRGlnaUNlcnQgSW5jMRkwFwYDVQQLExB3\n"
"d3cuZGlnaWNlcnQuY29tMSAwHgYDVQQDExdEaWdpQ2VydCBHbG9iYWwgUm9vdCBH\n"
"MjAeFw0xMzA4MDExMjAwMDBaFw0zODAxMTUxMjAwMDBaMGExCzAJBgNVBAYTAlVT\n"
"MRUwEwYDVQQKEwxEaWdpQ2VydCBJbmMxGTAXBgNVBAsTEHd3dy5kaWdpY2VydC5j\n"
"b20xIDAeBgNVBAMTF0RpZ2lDZXJ0IEdsb2JhbCBSb290IEcyMIIBIjANBgkqhkiG\n"
"9w0BAQEFAAOCAQ8AMIIBCgKCAQEAuzfNNNx7a8myaJCtSnX/RrohCgiN9RlUyfuI\n"
"2/Ou8jqJkTx65qsGGmvPrC3oXgkkRLpimn7Wo6h+4FR1IAWsULecYxpsMNzaHxmx\n"
"1x7e/dfgy5SDN67sH0NO3Xss0r0upS/kqbitOtSZpLYl6ZtrAGCSYP9PIUkY92eQ\n"
"q2EGnI/yuum06ZIya7XzV+hdG82MHauVBJVJ8zUtluNJbd134/tJS7SsVQepj5Wz\n"
"tCO7TG1F8PapspUwtP1MVYwnSlcUfIKdzXOS0xZKBgyMUNGPHgm+F6HmIcr9g+UQ\n"
"vIOlCsRnKPZzFBQ9RnbDhxSJITRNrw9FDKZJobq7nMWxM4MphQIDAQABo0IwQDAP\n"
"BgNVHRMBAf8EBTADAQH/MA4GA1UdDwEB/wQEAwIBhjAdBgNVHQ4EFgQUTiJUIBiV\n"
"5uNu5g/6+rkS7QYXjzkwDQYJKoZIhvcNAQELBQADggEBAGBnKJRvDkhj6zHd6mcY\n"
"1Yl9PMWLSn/pvtsrF9+wX3N3KjITOYFnQoQj8kVnNeyIv/iPsGEMNKSuIEyExtv4\n"
"NeF22d+mQrvHRAiGfzZ0JFrabA0UWTW98kndth/Jsw1HKj2ZL7tcu7XUIOGZX1NG\n"
"Fdtom/DzMNU+MeKNhJ7jitralj41E6Vf8PlwUHBHQRFXGU7Aj64GxJUTFy8bJZ91\n"
"8rGOmaFvE7FBcf6IKshPECBV1/MUReXgRPTqh5Uykw7+U0b6LJ3/iyK5S9kJRaTe\n"
"pLiaWN0bfVKfjllDiIGknibVb63dDcY3fe0Dkhvld1927jyNxF1WW6LZZm6zNTfl\n"
"MrY=\n"
"-----END CERTIFICATE-----\n";

DHT dht(DHTPIN, DHTTYPE);
WiFiClientSecure tlsClient;
PubSubClient mqttClient(tlsClient);
Preferences prefs;

enum StatusCO2 { STATUS_INIT, STATUS_AMAN, STATUS_WASPADA, STATUS_BAHAYA };
StatusCO2 statusSekarang = STATUS_INIT;

// Konfigurasi lokasi aktif (dibangun dari NVS)
char cfgGedung[25];
char cfgLantai[25];
char cfgRuang[25];
char topicUdara[96];
char topicStatus[96];

// Moving average filter
struct MovingAvg {
  float buf[FILTER_WINDOW];
  uint8_t idx;
  uint8_t count;

  void reset() {
    idx = 0;
    count = 0;
    for (uint8_t i = 0; i < FILTER_WINDOW; i++) buf[i] = 0.0f;
  }

  float push(float v) {
    buf[idx] = v;
    idx = (idx + 1) % FILTER_WINDOW;
    if (count < FILTER_WINDOW) count++;
    float sum = 0.0f;
    for (uint8_t i = 0; i < count; i++) sum += buf[i];
    return sum / (float)count;
  }
};

MovingAvg co2Filter;
MovingAvg tempFilter;
MovingAvg rhFilter;

// Struktur ring buffer store-and-forward
struct SFHeader {
  uint32_t magic;
  uint16_t cap;
  uint16_t head;
  uint16_t count;
  uint16_t reserved;
};

struct SFItem {
  uint32_t seq;
  char topic[96];
  char payload[200];
};

SFItem sfBuf[SF_CAP];
uint16_t sfHead  = 0;
uint16_t sfCount = 0;
bool sfReady     = false;

unsigned long startTime   = 0;
unsigned long lastSample  = 0;
unsigned long windowStart = 0;
unsigned long lastWifiTry = 0;
unsigned long lastMqttTry = 0;
unsigned long lastFlush   = 0;
bool pertamaKali          = true;
bool ntpStarted           = false;
uint32_t lastSeq          = 0;

// Buffer perintah Serial Monitor (non-blocking)
char serialBuf[80];
size_t serialLen = 0;

// Akumulator jendela 60 detik (memakai nilai terfilter)
float co2Sum      = 0.0f;
int co2Min        = 0;
int co2Max        = 0;
uint16_t co2Count = 0;
float tempSum     = 0.0f;
float rhSum       = 0.0f;
uint16_t dhtCount = 0;

void resetWindow(unsigned long now) {
  windowStart = now;
  co2Sum   = 0.0f;
  co2Min   = 0;
  co2Max   = 0;
  co2Count = 0;
  tempSum  = 0.0f;
  rhSum    = 0.0f;
  dhtCount = 0;
}

bool validSegment(const char* s) {
  size_t len = strlen(s);
  if (len == 0 || len > 24) return false;
  for (size_t i = 0; i < len; i++) {
    char c = s[i];
    bool ok = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
              (c >= '0' && c <= '9') || c == '-' || c == '_';
    if (!ok) return false;
  }
  return true;
}

void bangunTopik() {
  snprintf(topicUdara, sizeof(topicUdara), "kampus/%s/%s/%s/udara",
           cfgGedung, cfgLantai, cfgRuang);
  snprintf(topicStatus, sizeof(topicStatus), "kampus/%s/%s/%s/status",
           cfgGedung, cfgLantai, cfgRuang);
}

void muatKonfigurasi() {
  String g = prefs.getString("gedung", DEFAULT_GEDUNG);
  String l = prefs.getString("lantai", DEFAULT_LANTAI);
  String r = prefs.getString("ruang", DEFAULT_RUANG);

  strlcpy(cfgGedung, validSegment(g.c_str()) ? g.c_str() : DEFAULT_GEDUNG, sizeof(cfgGedung));
  strlcpy(cfgLantai, validSegment(l.c_str()) ? l.c_str() : DEFAULT_LANTAI, sizeof(cfgLantai));
  strlcpy(cfgRuang,  validSegment(r.c_str()) ? r.c_str() : DEFAULT_RUANG,  sizeof(cfgRuang));

  bangunTopik();
}

void cetakKonfigurasi() {
  Serial.println("[CFG] Konfigurasi node aktif:");
  Serial.printf("      node_id      = %s\n", NODE_ID);
  Serial.printf("      gedung       = %s\n", cfgGedung);
  Serial.printf("      lantai       = %s\n", cfgLantai);
  Serial.printf("      ruang        = %s\n", cfgRuang);
  Serial.printf("      topic_udara  = %s\n", topicUdara);
  Serial.printf("      topic_status = %s\n", topicStatus);
  Serial.printf("      lastSeq      = %lu\n", (unsigned long)lastSeq);
  Serial.printf("      sf_queue     = %u/%u (LittleFS=%s)\n",
                sfCount, SF_CAP, sfReady ? "OK" : "RAM-only");
}

void simpanAntrean() {
  if (!sfReady) return;
  if (sfCount == 0) {
    if (LittleFS.exists(SF_QUEUE_FILE)) LittleFS.remove(SF_QUEUE_FILE);
    return;
  }

  if (LittleFS.exists(SF_QUEUE_TEMP)) LittleFS.remove(SF_QUEUE_TEMP);
  File f = LittleFS.open(SF_QUEUE_TEMP, FILE_WRITE);
  if (!f) {
    Serial.println("[SF] Gagal membuka file sementara LittleFS.");
    return;
  }

  SFHeader hdr = { SF_MAGIC, SF_CAP, 0, sfCount, 0 };
  bool ok = (f.write((const uint8_t*)&hdr, sizeof(hdr)) == sizeof(hdr));
  for (uint16_t i = 0; ok && i < sfCount; i++) {
    uint16_t idx = (sfHead + i) % SF_CAP;
    ok = (f.write((const uint8_t*)&sfBuf[idx], sizeof(SFItem)) == sizeof(SFItem));
  }
  f.close();

  if (ok) {
    if (LittleFS.exists(SF_QUEUE_FILE)) LittleFS.remove(SF_QUEUE_FILE);
    if (!LittleFS.rename(SF_QUEUE_TEMP, SF_QUEUE_FILE)) {
      Serial.println("[SF] Gagal rename file antrean LittleFS.");
    }
  } else {
    LittleFS.remove(SF_QUEUE_TEMP);
    Serial.println("[SF] Gagal menulis antrean ke LittleFS.");
  }
}

void muatAntrean() {
  sfHead = 0;
  sfCount = 0;
  if (!sfReady || !LittleFS.exists(SF_QUEUE_FILE)) return;

  File f = LittleFS.open(SF_QUEUE_FILE, FILE_READ);
  if (!f) return;

  SFHeader hdr;
  if (f.read((uint8_t*)&hdr, sizeof(hdr)) != sizeof(hdr) ||
      hdr.magic != SF_MAGIC || hdr.cap != SF_CAP || hdr.count > SF_CAP) {
    f.close();
    Serial.println("[SF] File antrean tidak valid, direset.");
    LittleFS.remove(SF_QUEUE_FILE);
    return;
  }

  for (uint16_t i = 0; i < hdr.count; i++) {
    if (f.read((uint8_t*)&sfBuf[i], sizeof(SFItem)) != sizeof(SFItem)) {
      f.close();
      sfHead = 0;
      sfCount = 0;
      Serial.println("[SF] File antrean terpotong, direset.");
      LittleFS.remove(SF_QUEUE_FILE);
      return;
    }
    sfBuf[i].topic[sizeof(sfBuf[i].topic) - 1] = '\0';
    sfBuf[i].payload[sizeof(sfBuf[i].payload) - 1] = '\0';
  }
  f.close();
  sfHead = 0;
  sfCount = hdr.count;
  Serial.printf("[SF] Memuat %u paket tertunda dari LittleFS.\n", sfCount);
}

void enqueueSF(uint32_t seq, const char* topic, const char* payload) {
  if (sfCount == SF_CAP) {
    uint32_t droppedSeq = sfBuf[sfHead].seq;
    sfHead = (sfHead + 1) % SF_CAP;
    sfCount--;
    Serial.printf("[SF WARN] Buffer penuh! Paket terlama seq=%lu ditimpa.\n",
                  (unsigned long)droppedSeq);
  }
  uint16_t tail = (sfHead + sfCount) % SF_CAP;
  sfBuf[tail].seq = seq;
  strlcpy(sfBuf[tail].topic, topic, sizeof(sfBuf[tail].topic));
  strlcpy(sfBuf[tail].payload, payload, sizeof(sfBuf[tail].payload));
  sfCount++;

  simpanAntrean();
  Serial.printf("[SF QUEUE] seq=%lu disimpan (antrean=%u/%u) -> %s\n",
                (unsigned long)seq, sfCount, SF_CAP, topic);
}

void flushAntrean() {
  if (sfCount == 0) return;
  if (WiFi.status() != WL_CONNECTED || !mqttClient.connected()) return;
  unsigned long flushNow = millis();
  if (lastFlush != 0 && (flushNow - lastFlush < FLUSH_INTERVAL_MS)) return;

  SFItem& item = sfBuf[sfHead];
  if (mqttClient.publish(item.topic, item.payload, false)) {
    lastFlush = millis();
    uint32_t sentSeq = item.seq;
    sfHead = (sfHead + 1) % SF_CAP;
    sfCount--;
    simpanAntrean();
    Serial.printf("[SF FLUSH] seq=%lu terkirim (sisa=%u) topic=%s\n",
                  (unsigned long)sentSeq, sfCount, item.topic);
  } else {
    lastFlush = millis();
    Serial.printf("[SF ERR] Gagal kirim ulang seq=%lu, dicoba lagi.\n",
                  (unsigned long)item.seq);
  }
}

void prosesPerintahSerial(const char* line) {
  if (strcmp(line, "HELP") == 0) {
    Serial.println("[CFG] Perintah yang tersedia (line ending: Newline):");
    Serial.println("      SHOW");
    Serial.println("      SET gedung=<nilai>");
    Serial.println("      SET lantai=<nilai>");
    Serial.println("      SET ruang=<nilai>");
    Serial.println("      REBOOT");
    return;
  }
  if (strcmp(line, "SHOW") == 0) {
    cetakKonfigurasi();
    return;
  }
  if (strcmp(line, "REBOOT") == 0) {
    Serial.println("[CFG] Restart ESP32...");
    delay(150);
    ESP.restart();
    return;
  }
  if (strncmp(line, "SET ", 4) == 0) {
    const char* kv = line + 4;
    const char* eq = strchr(kv, '=');
    if (!eq) {
      Serial.println("[CFG ERR] Format salah. Contoh: SET ruang=rkoleksi");
      return;
    }
    char key[16];
    size_t klen = (size_t)(eq - kv);
    if (klen == 0 || klen >= sizeof(key)) {
      Serial.println("[CFG ERR] Nama kunci tidak valid.");
      return;
    }
    memcpy(key, kv, klen);
    key[klen] = '\0';
    const char* val = eq + 1;

    if (!validSegment(val)) {
      Serial.println("[CFG ERR] Nilai harus 1-24 karakter [a-zA-Z0-9_-].");
      return;
    }

    if (strcmp(key, "gedung") == 0) {
      strlcpy(cfgGedung, val, sizeof(cfgGedung));
      prefs.putString("gedung", cfgGedung);
    } else if (strcmp(key, "lantai") == 0) {
      strlcpy(cfgLantai, val, sizeof(cfgLantai));
      prefs.putString("lantai", cfgLantai);
    } else if (strcmp(key, "ruang") == 0) {
      strlcpy(cfgRuang, val, sizeof(cfgRuang));
      prefs.putString("ruang", cfgRuang);
    } else {
      Serial.println("[CFG ERR] Kunci hanya boleh: gedung, lantai, ruang.");
      return;
    }

    bangunTopik();
    Serial.printf("[CFG OK] %s=%s disimpan ke NVS.\n", key, val);
    Serial.printf("         topic_udara  = %s\n", topicUdara);
    Serial.printf("         topic_status = %s\n", topicStatus);
    Serial.println("         Ketik REBOOT untuk memverifikasi persistensi & menyambung ulang LWT.");
    if (mqttClient.connected()) mqttClient.disconnect();
    return;
  }

  Serial.printf("[CFG ERR] Perintah tidak dikenal: '%s' (ketik HELP)\n", line);
}

void bacaSerialNonBlocking() {
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      serialBuf[serialLen] = '\0';
      if (serialLen > 0) prosesPerintahSerial(serialBuf);
      serialLen = 0;
    } else if (serialLen < sizeof(serialBuf) - 1) {
      serialBuf[serialLen++] = c;
    }
  }
}

void terapkanLED(StatusCO2 status) {
  switch (status) {
    case STATUS_AMAN:
      digitalWrite(LED_HIJAU, HIGH);
      digitalWrite(LED_KUNING, LOW);
      digitalWrite(LED_MERAH, LOW);
      break;
    case STATUS_WASPADA:
      digitalWrite(LED_HIJAU, LOW);
      digitalWrite(LED_KUNING, HIGH);
      digitalWrite(LED_MERAH, LOW);
      break;
    case STATUS_BAHAYA:
      digitalWrite(LED_HIJAU, LOW);
      digitalWrite(LED_KUNING, LOW);
      digitalWrite(LED_MERAH, HIGH);
      break;
    default:
      digitalWrite(LED_HIJAU, LOW);
      digitalWrite(LED_KUNING, LOW);
      digitalWrite(LED_MERAH, LOW);
      break;
  }
}

StatusCO2 hitungStatus(int co2, StatusCO2 lama) {
  if (lama == STATUS_BAHAYA) {
    if (co2 < BATAS_BAHAYA - HYSTERESIS) {
      return (co2 < BATAS_WASPADA - HYSTERESIS) ? STATUS_AMAN : STATUS_WASPADA;
    }
    return STATUS_BAHAYA;
  }
  if (lama == STATUS_WASPADA) {
    if (co2 >= BATAS_BAHAYA) return STATUS_BAHAYA;
    if (co2 < BATAS_WASPADA - HYSTERESIS) return STATUS_AMAN;
    return STATUS_WASPADA;
  }
  if (co2 >= BATAS_BAHAYA) return STATUS_BAHAYA;
  if (co2 >= BATAS_WASPADA) return STATUS_WASPADA;
  return STATUS_AMAN;
}

time_t getValidEpoch() {
  time_t now = time(nullptr);
  return (now >= 1700000000) ? now : 0;
}

float bacaPinMilliVolts() {
  uint32_t total = 0;
  for (int i = 0; i < ADC_SAMPLES; i++) {
    total += analogReadMilliVolts(MQ135_PIN);
    delayMicroseconds(200);
  }
  return (float)total / (float)ADC_SAMPLES;
}

void kelolaJaringan(unsigned long now) {
  if (WiFi.status() != WL_CONNECTED) {
    if (now - lastWifiTry >= WIFI_RETRY_MS) {
      lastWifiTry = now;
      Serial.println("[WiFi] Menghubungkan ulang...");
      WiFi.reconnect();
    }
    return;
  }

  if (!ntpStarted) {
    configTime(0, 0, "pool.ntp.org", "time.nist.gov");
    ntpStarted = true;
    Serial.println("[NTP] Sinkronisasi waktu UTC dimulai...");
  }

  if (mqttClient.connected()) {
    mqttClient.loop();
    return;
  }

  if (getValidEpoch() == 0) {
    return;
  }

  if (now - lastMqttTry >= MQTT_RETRY_MS) {
    lastMqttTry = now;
    Serial.println("[MQTT] Konek ke EMQX TLS 8883...");
    bool ok = mqttClient.connect(
      CLIENT_ID,
      MQTT_USER,
      MQTT_PASS,
      topicStatus,
      1,         // willQoS
      true,      // willRetain
      "offline", // willMessage
      true       // cleanSession
    );
    if (ok) {
      Serial.printf("[MQTT] Terhubung (status topic=%s).\n", topicStatus);
      mqttClient.publish(topicStatus, "online", true);
    } else {
      Serial.printf("[MQTT] Gagal, state=%d\n", mqttClient.state());
    }
  }
}

void bacaSensorDanLED(bool masihWarmup) {
  float rhRaw   = dht.readHumidity();
  float suhuRaw = dht.readTemperature();

  if (!isnan(rhRaw) && !isnan(suhuRaw)) {
    float suhuFilt = tempFilter.push(suhuRaw);
    float rhFilt   = rhFilter.push(rhRaw);
    Serial.printf("[DHT22] Suhu raw=%.1f C | filt=%.1f C || RH raw=%.1f %% | filt=%.1f %% (n=%u)\n",
                  suhuRaw, suhuFilt, rhRaw, rhFilt, tempFilter.count);
    if (!masihWarmup) {
      tempSum += suhuFilt;
      rhSum   += rhFilt;
      dhtCount++;
    }
  } else {
    Serial.println("[DHT22] Gagal baca! Cek kabel D23.");
  }

  float vPinMv = bacaPinMilliVolts();
  float vRL    = (vPinMv / 1000.0f) * DIVIDER_RATIO;

  if (vPinMv < 150.0f || vRL >= VCC_MQ - 0.05f) {
    Serial.printf("[MQ-135] Tegangan di luar rentang aman/linear (Vpin=%.0f mV, V_RL=%.2f V). Cek R1/R2 & 5V.\n", vPinMv, vRL);
    statusSekarang = STATUS_INIT;
    terapkanLED(statusSekarang);
    return;
  }

  float rsKohm = ((VCC_MQ / vRL) - 1.0f) * RLOAD_KOHM;
  float r0Cal  = rsKohm * powf(ATMOCO2 / MQ135_PARA, 1.0f / MQ135_PARB);
  float co2Est = MQ135_PARA * powf(rsKohm / RZERO_CAL, -MQ135_PARB);

  if (isnan(co2Est) || isinf(co2Est) || co2Est <= 0.0f) {
    Serial.println("[MQ-135] Nilai estimasi tidak valid.");
    return;
  }

  float co2Filt  = co2Filter.push(co2Est);
  int co2FiltInt = (int)roundf(co2Filt);
  Serial.printf(
    "[MQ-135] Vpin=%.0f mV | V_RL=%.2f V | Rs=%.2f k | R0_cal=%.2f k | CO2 raw=%.1f ppm | filt=%.1f ppm (n=%u)%s\n",
    vPinMv, vRL, rsKohm, r0Cal, co2Est, co2Filt, co2Filter.count, masihWarmup ? " (warm-up)" : ""
  );

  if (masihWarmup) {
    statusSekarang = STATUS_INIT;
    terapkanLED(statusSekarang);
  } else {
    co2Sum += co2Filt;
    if (co2Count == 0) {
      co2Min = co2FiltInt;
      co2Max = co2FiltInt;
    } else {
      if (co2FiltInt < co2Min) co2Min = co2FiltInt;
      if (co2FiltInt > co2Max) co2Max = co2FiltInt;
    }
    co2Count++;

    statusSekarang = hitungStatus(co2FiltInt, statusSekarang);
    terapkanLED(statusSekarang);
  }
}

void cobaKirimAgregasi(unsigned long now) {
  time_t epoch = getValidEpoch();

  if (co2Count == 0 || dhtCount == 0) {
    Serial.println("[AGG] Data belum lengkap, jendela ini dilewati.");
    resetWindow(now);
    return;
  }

  if (epoch == 0) {
    Serial.println("[AGG] NTP belum pernah sinkron (epoch=0), jendela ini dilewati.");
    resetWindow(now);
    return;
  }

  float co2Avg     = co2Sum / (float)co2Count;
  float tempAvg    = tempSum / (float)dhtCount;
  float rhAvg      = rhSum / (float)dhtCount;
  uint32_t nextSeq = lastSeq + 1;

  char payload[200];
  int len = snprintf(
    payload, sizeof(payload),
    "{\"id\":\"%s\",\"seq\":%lu,\"ts\":%lu,\"co2_avg\":%.1f,\"co2_min\":%d,\"co2_max\":%d,\"t\":%.1f,\"rh\":%.1f}",
    NODE_ID,
    (unsigned long)nextSeq,
    (unsigned long)epoch,
    co2Avg,
    co2Min,
    co2Max,
    tempAvg,
    rhAvg
  );

  if (len <= 0 || len >= (int)sizeof(payload)) {
    Serial.println("[AGG] Error format JSON.");
    resetWindow(now);
    return;
  }

  bool networkReady = (WiFi.status() == WL_CONNECTED && mqttClient.connected());
  if (networkReady && sfCount == 0) {
    if (mqttClient.publish(topicUdara, payload, false)) {
      lastSeq = nextSeq;
      prefs.putULong("seq", lastSeq);
      Serial.printf("[MQTT OK] seq=%lu topic=%s -> %s\n",
                    (unsigned long)lastSeq, topicUdara, payload);
      resetWindow(now);
      return;
    }
    Serial.println("[MQTT ERR] Gagal publish, dipindah ke antrean store-and-forward.");
  }

  // Simpan seq secara monoton ke NVS dan masukkan payload ke FIFO store-and-forward
  lastSeq = nextSeq;
  prefs.putULong("seq", lastSeq);
  enqueueSF(nextSeq, topicUdara, payload);
  resetWindow(now);
}

void setup() {
  Serial.begin(115200);

  pinMode(LED_MERAH, OUTPUT);
  pinMode(LED_KUNING, OUTPUT);
  pinMode(LED_HIJAU, OUTPUT);

  digitalWrite(LED_MERAH, HIGH);
  digitalWrite(LED_KUNING, HIGH);
  digitalWrite(LED_HIJAU, HIGH);
  delay(1000);
  terapkanLED(STATUS_INIT);

  analogReadResolution(12);
  analogSetPinAttenuation(MQ135_PIN, ADC_11db);

  co2Filter.reset();
  tempFilter.reset();
  rhFilter.reset();

  dht.begin();

  // Mulai default di 806 biar seq pertama 807 lolos filter replay_state.json
  prefs.begin("iaq-node2", false);
  lastSeq = prefs.getULong("seq", 806);
  muatKonfigurasi();

  sfReady = LittleFS.begin(true);
  if (sfReady) {
    muatAntrean();
  } else {
    Serial.println("[SF WARN] LittleFS gagal mount, memakai buffer RAM sementara.");
  }

  cetakKonfigurasi();
  Serial.println("Ketik HELP di Serial Monitor untuk perintah konfigurasi lokasi.");

  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  lastWifiTry = millis();

  tlsClient.setCACert(ROOT_CA);
  mqttClient.setServer(MQTT_HOST, MQTT_PORT);
  mqttClient.setBufferSize(512);
  mqttClient.setKeepAlive(30);

  startTime = millis();
  resetWindow(startTime);
  Serial.println("Node 2 siap (MQ-135 + DHT22 + MovingAvg 5 + Store-and-Forward + NVS Config + MQTT TLS).");
}

void loop() {
  unsigned long now = millis();
  bacaSerialNonBlocking();
  kelolaJaringan(now);
  flushAntrean();

  bool masihWarmup = (now - startTime) < WARMUP_MS;
  if (masihWarmup) {
    windowStart = now;
  }

  if (pertamaKali || (now - lastSample >= SAMPLE_INTERVAL_MS)) {
    pertamaKali = false;
    lastSample = now;
    bacaSensorDanLED(masihWarmup);
    Serial.println("--------------------------------");
  }

  if (!masihWarmup && (now - windowStart >= PUBLISH_INTERVAL_MS)) {
    cobaKirimAgregasi(now);
  }
}