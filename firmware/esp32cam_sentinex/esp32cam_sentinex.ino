/*
 * SENTINEX - ESP32-CAM node (AI-Thinker board)
 * Captures JPEG frames, POSTs them to the Flask server and sounds the buzzer
 * when the server answers "BUZZ dog" or "BUZZ monkey".
 *
 *   DOG    -> one long, LOW-pitch tone   (DOG_FREQ_HZ)
 *   MONKEY -> four short, HIGH-pitch beeps (MONKEY_FREQ_HZ)
 *
 * Arduino IDE: Board = "AI Thinker ESP32-CAM", Partition = "Huge APP". No extra libraries needed.
 * Wiring: Buzzer(+) -> GPIO 13, Buzzer(-) -> GND
 *         (use an NPN transistor + 1k base resistor if the buzzer draws > 20 mA)
 *
 * IMPORTANT: different pitches need a PASSIVE buzzer (a bare piezo disc or a "passive buzzer module").
 * An ACTIVE buzzer has a built-in oscillator and always sounds the same pitch, whatever frequency is sent;
 * with an active buzzer the dog/monkey alerts are still told apart by their different patterns.
 *
 * The tone is generated in software (no LEDC/PWM), so it never clashes with the camera clock on any
 * ESP32 Arduino core version (2.x or 3.x).
 */
#include <WiFi.h>
#include <HTTPClient.h>
#include "esp_camera.h"

// ================== EDIT THESE ==================
const char* WIFI_SSID   = "YOUR_WIFI_SSID";
const char* WIFI_PASS   = "YOUR_WIFI_PASSWORD";
const char* SERVER_IP   = "192.168.1.100"; // LAN IP of the PC running app.py
const int   SERVER_PORT = 5000;
const char* DEVICE_NO   = "SNTX-003";        // must equal the Device Number you registered on the website

// ---- Buzzer sound settings (change freely) ----
const unsigned int DOG_FREQ_HZ      = 800;   // dog    : deep tone
const unsigned int DOG_DURATION_MS  = 900;   // dog    : one long tone

const unsigned int MONKEY_FREQ_HZ     = 2500; // monkey : sharp, high tone
const unsigned int MONKEY_BEEP_MS     = 120;  // monkey : length of each beep
const unsigned int MONKEY_GAP_MS      = 80;   // monkey : silence between beeps
const int          MONKEY_BEEP_COUNT  = 4;    // monkey : number of beeps
// ================================================

#define BUZZER_PIN 13
#define LED_PIN     4     // on-board white flash LED

// AI-Thinker ESP32-CAM pins
#define PWDN_GPIO_NUM 32
#define RESET_GPIO_NUM -1
#define XCLK_GPIO_NUM 0
#define SIOD_GPIO_NUM 26
#define SIOC_GPIO_NUM 27
#define Y9_GPIO_NUM 35
#define Y8_GPIO_NUM 34
#define Y7_GPIO_NUM 39
#define Y6_GPIO_NUM 36
#define Y5_GPIO_NUM 21
#define Y4_GPIO_NUM 19
#define Y3_GPIO_NUM 18
#define Y2_GPIO_NUM 5
#define VSYNC_GPIO_NUM 25
#define HREF_GPIO_NUM 23
#define PCLK_GPIO_NUM 22

String url;
HTTPClient http;

// Play a square wave of `freq` Hz on the buzzer for `ms` milliseconds (blocking). LED flashes with it.
void playTone(unsigned int freq, unsigned int ms) {
  if (freq == 0) { delay(ms); return; }
  unsigned long halfPeriodUs = 500000UL / freq;
  unsigned long cycles = ((unsigned long)freq * ms) / 1000UL;
  digitalWrite(LED_PIN, HIGH);
  for (unsigned long i = 0; i < cycles; i++) {
    digitalWrite(BUZZER_PIN, HIGH);
    delayMicroseconds(halfPeriodUs);
    digitalWrite(BUZZER_PIN, LOW);
    delayMicroseconds(halfPeriodUs);
  }
  digitalWrite(LED_PIN, LOW);
}

// Species-specific alert sounds
void ringFor(const String& species) {
  if (species == "monkey") {
    for (int i = 0; i < MONKEY_BEEP_COUNT; i++) {
      playTone(MONKEY_FREQ_HZ, MONKEY_BEEP_MS);
      delay(MONKEY_GAP_MS);
    }
  } else {                                   // dog
    playTone(DOG_FREQ_HZ, DOG_DURATION_MS);
  }
}

bool startCamera() {
  camera_config_t c;
  c.ledc_channel = LEDC_CHANNEL_0; c.ledc_timer = LEDC_TIMER_0;
  c.pin_d0 = Y2_GPIO_NUM; c.pin_d1 = Y3_GPIO_NUM; c.pin_d2 = Y4_GPIO_NUM; c.pin_d3 = Y5_GPIO_NUM;
  c.pin_d4 = Y6_GPIO_NUM; c.pin_d5 = Y7_GPIO_NUM; c.pin_d6 = Y8_GPIO_NUM; c.pin_d7 = Y9_GPIO_NUM;
  c.pin_xclk = XCLK_GPIO_NUM; c.pin_pclk = PCLK_GPIO_NUM; c.pin_vsync = VSYNC_GPIO_NUM;
  c.pin_href = HREF_GPIO_NUM; c.pin_sccb_sda = SIOD_GPIO_NUM; c.pin_sccb_scl = SIOC_GPIO_NUM;
  c.pin_pwdn = PWDN_GPIO_NUM; c.pin_reset = RESET_GPIO_NUM;
  c.xclk_freq_hz = 20000000; c.pixel_format = PIXFORMAT_JPEG;
  c.grab_mode = CAMERA_GRAB_LATEST;
  if (psramFound()) {
    c.frame_size = FRAMESIZE_VGA;   // 640x480 - good balance for YOLO
    c.jpeg_quality = 12; c.fb_count = 2; c.fb_location = CAMERA_FB_IN_PSRAM;
  } else {
    c.frame_size = FRAMESIZE_QVGA; c.jpeg_quality = 14; c.fb_count = 1; c.fb_location = CAMERA_FB_IN_DRAM;
  }
  return esp_camera_init(&c) == ESP_OK;
}

void connectWiFi() {
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.print("Connecting WiFi");
  while (WiFi.status() != WL_CONNECTED) { delay(400); Serial.print("."); }
  Serial.print("\nConnected, IP: "); Serial.println(WiFi.localIP());
}

void setup() {
  Serial.begin(115200);
  pinMode(BUZZER_PIN, OUTPUT); pinMode(LED_PIN, OUTPUT);
  digitalWrite(BUZZER_PIN, LOW); digitalWrite(LED_PIN, LOW);
  if (!startCamera()) {
    Serial.println("Camera init FAILED");
    while (true) { playTone(3000, 100); delay(100); }
  }
  connectWiFi();
  url = String("http://") + SERVER_IP + ":" + SERVER_PORT + "/api/frame/" + DEVICE_NO;
  Serial.println("Posting to: " + url);

  // Boot self-test: you hear the dog tone, then the monkey tone, so you can check the pitches.
  Serial.println("Sound test: dog tone, then monkey tone");
  playTone(DOG_FREQ_HZ, 400);
  delay(250);
  playTone(MONKEY_FREQ_HZ, 200);
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) connectWiFi();

  camera_fb_t* fb = esp_camera_fb_get();
  if (!fb) { Serial.println("Capture failed"); delay(200); return; }

  http.begin(url);
  http.addHeader("Content-Type", "image/jpeg");
  http.setReuse(true);
  http.setTimeout(5000);
  int code = http.POST(fb->buf, fb->len);
  esp_camera_fb_return(fb);

  if (code == 200) {
    String reply = http.getString();          // "OK" | "BUZZ dog" | "BUZZ monkey"
    if (reply.startsWith("BUZZ")) {
      String sp = reply.substring(5); sp.trim();
      Serial.println("ALERT: " + sp);
      ringFor(sp);
    }
  } else if (code == 404) {
    Serial.println("Server says this DEVICE_NO is not registered - register it on the website first.");
    delay(2000);
  } else {
    Serial.printf("HTTP error: %d\n", code);
    http.end(); delay(500);
  }
}