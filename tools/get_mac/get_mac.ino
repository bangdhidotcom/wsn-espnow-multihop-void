/*
  get_mac.ino
  -----------------------------
  ESP32 - Mencetak Alamat MAC Address
  (untuk keperluan konfigurasi node WSN / ESP-NOW)

  Cara kerja:
    - Mengaktifkan modul WiFi pada mode Station (WIFI_STA).
    - Membaca alamat MAC Address perangkat.
    - Mencetaknya ke Serial Monitor (baud 115200) tiap 2 detik.

  Catatan:
    Pada ESP32, MAC Station (STA) adalah alamat yang biasanya
    dipakai sebagai "address" pengirim saat komunikasi ESP-NOW.
*/

#include "WiFi.h"

// Interval cetak dalam milidetik (2 detik)
const unsigned long INTERVAL = 2000;

void setup() {
  // Inisialisasi Serial Monitor dengan baud rate 115200
  Serial.begin(115200);
  delay(1000);  // Beri waktu agar port Serial siap (khusus USB-CDC/JTAG)

  // Aktifkan modul WiFi dalam mode Station (WIFI_STA)
  WiFi.mode(WIFI_STA);

  Serial.println();
  Serial.println("==============================");
  Serial.println("  ESP32 - Info MAC Address");
  Serial.println("==============================");
  Serial.print("Mode WiFi   : WIFI_STA (Station)");
  Serial.println();
  Serial.print("MAC Address : ");
  Serial.println(WiFi.macAddress());
  Serial.println("==============================");
  Serial.println("Mencetak ulang tiap 2 detik...");
  Serial.println();
}

void loop() {
  // Cetak MAC Address secara berulang tiap 2 detik
  Serial.print("MAC Address : ");
  Serial.println(WiFi.macAddress());

  delay(INTERVAL);
}
