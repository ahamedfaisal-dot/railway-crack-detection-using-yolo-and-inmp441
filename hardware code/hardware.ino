#include <WiFi.h>
#include <HTTPClient.h>
#include <TinyGPS++.h>
#include <HardwareSerial.h>
#include <driver/i2s.h>
#include <ESP32Servo.h>
#include <math.h>

// ---------------- WIFI ----------------
const char* ssid = "Dontsmuggle";
const char* password = "faisal123";
const char* serverName = "http://10.39.242.198:5000/data";

// ---------------- ULTRASONIC ----------------
#define TRIG 5
#define ECHO 18

// ---------------- SERVO ----------------
Servo myServo;
#define SERVO_PIN 13

// ---------------- GPS ----------------
TinyGPSPlus gps;
HardwareSerial gpsSerial(2);

// Default location if GPS fails
float defaultLat = 13.00831;
float defaultLng = 80.00331;

// ---------------- I2S MIC ----------------
#define I2S_WS 25
#define I2S_SD 33
#define I2S_SCK 26

#define I2S_PORT I2S_NUM_0
#define BUFFER_LEN 128
int16_t sBuffer[BUFFER_LEN];

// ---------------- DISTANCE ----------------
float getDistance() {
  digitalWrite(TRIG, LOW);
  delayMicroseconds(2);
  digitalWrite(TRIG, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG, LOW);

  long duration = pulseIn(ECHO, HIGH, 30000);
  if (duration == 0) return -1;
  return duration * 0.034 / 2;
}

// ---------------- SOUND LEVEL ----------------
int getSoundLevel() {
  size_t bytes_read;
  i2s_read(I2S_PORT, &sBuffer, sizeof(sBuffer), &bytes_read, portMAX_DELAY);

  long sum = 0;
  for (int i = 0; i < BUFFER_LEN; i++) {
    sum += (long)sBuffer[i] * sBuffer[i];
  }

  float rms = sqrt(sum / (float)BUFFER_LEN);
  return (int)rms;
}

// ---------------- SETUP ----------------
void setup() {
  Serial.begin(115200);

  pinMode(TRIG, OUTPUT);
  pinMode(ECHO, INPUT);

  // ✅ Servo (ESP32 FIX)
  myServo.setPeriodHertz(50);
  myServo.attach(SERVO_PIN, 500, 2400);
  myServo.write(138);

  // GPS
  gpsSerial.begin(9600, SERIAL_8N1, 4, 2);

  // ✅ I2S CONFIG
  i2s_config_t config = {
    (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_RX),
    16000,
    I2S_BITS_PER_SAMPLE_16BIT,
    I2S_CHANNEL_FMT_ONLY_LEFT,
    I2S_COMM_FORMAT_I2S,
    0,
    4,
    BUFFER_LEN
  };

  // ✅ FIXED ORDER (IMPORTANT)
  i2s_pin_config_t pin_config = {
    I2S_SCK,   // BCLK
    I2S_WS,    // WS
    -1,        // data_out
    I2S_SD     // data_in
  };

  i2s_driver_install(I2S_PORT, &config, 0, NULL);
  i2s_set_pin(I2S_PORT, &pin_config);

  // WiFi
  WiFi.begin(ssid, password);
  Serial.print("Connecting WiFi...");
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.println("\nWiFi Connected!");
}

// ---------------- LOOP ----------------
void loop() {

  float distance = getDistance();
  int sound = getSoundLevel();

  // GPS read
  while (gpsSerial.available()) {
    gps.encode(gpsSerial.read());
  }

  float lat = gps.location.isValid() ? gps.location.lat() : defaultLat;
  float lng = gps.location.isValid() ? gps.location.lng() : defaultLng;

  // ---------------- SEND JSON ----------------
  if (WiFi.status() == WL_CONNECTED) {
    HTTPClient http;

    http.begin(serverName);
    http.addHeader("Content-Type", "application/json");

    String jsonData = "{";
    jsonData += "\"distance\":" + String(distance) + ",";
    jsonData += "\"latitude\":" + String(lat, 6) + ",";
    jsonData += "\"longitude\":" + String(lng, 6) + ",";
    jsonData += "\"sound_level\":" + String(sound) + ",";
    jsonData += "\"servo_angle\":138";
    jsonData += "}";

    int response = http.POST(jsonData);

    Serial.println("\n📤 Sending:");
    Serial.println(jsonData);
    Serial.println("Response: " + String(response));

    http.end();
  }

  delay(2000);
}