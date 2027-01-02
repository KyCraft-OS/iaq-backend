# IAQ Backend – Pemantauan Kualitas Udara Multi-Ruang Perpustakaan Kampus

Repositori backend, pengujian keamanan, ekspor Grafana, serta skrip dan data mentah eksperimen (E1–E3) untuk proyek akhir IoT **Topik 3: Implementasi Sistem Pemantauan Kualitas Udara Multi-Ruang pada Area Perpustakaan Kampus** (Universitas Andalas).

Arsitektur backend menggunakan **EMQX Cloud (MQTT over TLS port 8883)**, **Python Ingestor** (validasi, *replay protection*, dan penulisan ke database), **InfluxDB v2**, serta **Grafana** yang dijalankan via Docker Compose.

## Dokumen & Video Demo

| Berkas | Link |
| :--- | :--- |
| Laporan PDF | [Lihat Laporan](./docs/Laporan_Akhir_UAS_Sister&IoT_Kelompok_1.pdf) |
| Slide Presentasi PDF | [Download PDF](./docs/Presentasi_Sister&IoT_Kelompok1_Topik3.pdf) |
| Video Demo YouTube | [Tonton di YouTube](https://youtu.be/EchJ16DSnuQ) |

[![Tonton Video Demo](https://img.youtube.com/vi/EchJ16DSnuQ/hqdefault.jpg)](https://youtu.be/EchJ16DSnuQ)

## Struktur Repositori

```text
iaq-backend/
├── docker-compose.yml               # Layanan InfluxDB v2 & Grafana
├── ingestor.py                      # Subscriber MQTT TLS, validasi payload, filter replay, & writer InfluxDB
├── virtual_node.py                  # Simulator node virtual (node2-rkoleksi)
├── test_security.py                 # Skrip uji keamanan (autentikasi, TLS, ACL)
├── ca.crt                           # Sertifikat publik Root CA EMQX Cloud (bukan private key)
├── mqtt_tls_8883.pcapng             # Bukti tangkapan trafik terenkripsi TLS port 8883
├── security_test_report.txt         # Hasil pengujian keamanan (Uji 1–3)
├── security.log                     # Log ingestor termasuk bukti [REPLAY_DROPPED]
├── .env.example                     # Templat variabel environment tanpa kredensial asli
├── .gitignore                       # Blokir .env, file state lokal, dan cache Python
├── AI_USAGE.md                      # Pengungkapan penggunaan AI generatif
├── grafana/
│   ├── iaq_dashboard.json           # Ekspor dashboard Grafana "IAQ Perpustakaan Kampus"
│   └── iaq_co2_alert_rule.json      # Ekspor alert rule CO2 (>1000 ppm, recovery 850 ppm)
└── experiments/
    ├── e1_network_load.py           # Simulasi beban jaringan MQTT
    ├── e1_raw_10s.csv               # Data sintetis interval 10 detik (8640 baris)
    ├── e1_agg_1m.csv                # Data sintetis agregasi 1 menit (1440 baris)
    ├── e1_summary.csv               # Ringkasan beban jaringan (1, 100, 1000 node)
    ├── e2_cardinality.py            # Benchmark kardinalitas series InfluxDB
    ├── e2_summary.csv               # Ringkasan kardinalitas, waktu tulis, & ukuran disk
    ├── e3_retention_query.py        # Benchmark retensi & downsampling InfluxDB
    ├── e3_summary.csv               # Ringkasan penyimpanan & latensi query 7 hari aligned
    └── e3_query_timings.csv         # Data mentah 20 iterasi latensi query per bucket
```

*Komponen dalam tahap integrasi lanjutan:* folder `/firmware` (node fisik ESP32 + MQ-135 + DHT22 & simulasi Wokwi) serta dokumentasi konfigurasi downsampling `/influxdb`.

## Prasyarat & Instalasi

1. Docker & Docker Compose terpasang.
2. Python 3.10+ beserta dependensi (`paho-mqtt>=2.0`, `influxdb-client`).
3. Akun/cluster EMQX Cloud Serverless dengan autentikasi per perangkat dan aturan ACL terpisah.

Salin templat environment dan lengkapi kredensial lokal:

```powershell
Copy-Item .env.example .env
# Edit .env dengan kredensial asli EMQX, InfluxDB, dan Grafana (file .env terblokir .gitignore)
docker compose up -d
```

## Menjalankan Layanan & Pengujian

```powershell
# 1. Jalankan ingestor & simulator node virtual (terminal terpisah)
python ingestor.py
python virtual_node.py

# 2. Jalankan pengujian keamanan (Tabel 1: autentikasi, plaintext 1883, ACL)
python test_security.py

# 3. Jalankan ulang eksperimen E1–E3
python experiments/e1_network_load.py
python experiments/e2_cardinality.py --nodes 1000 --points-per-node 10
python experiments/e3_retention_query.py --days 365 --nodes 1 --iterations 20
```

> Catatan E3: untuk perbandingan latensi query 7 hari yang adil (*apples-to-apples*) lintas waktu penulisan bucket, gunakan rentang waktu 7 hari terakhir yang disejajarkan ke timestamp data terakhir masing-masing bucket (mode *aligned 7d*).

## Visualisasi & Alerting Grafana

- **Dashboard (`grafana/iaq_dashboard.json`):** *IAQ Perpustakaan Kampus* dengan tiga panel (`CO2 Rata-rata(ppm)`, `Suhu`, dan `Kelembapan`) yang membaca bucket `iaq_1m`.
- **Alert Rule (`grafana/iaq_co2_alert_rule.json`):** `Co2 high > 1000 ppm` pada folder `IAQ Alerts` dan grup evaluasi `iaq-Co2-1m` (interval evaluasi `1m`, *pending period* `10m`, *keep firing for* `0s`, *custom recovery threshold* `850` ppm). *Contact point* saat ini masih `empty` dan belum dihubungkan ke penerima notifikasi eksternal.

## Ringkasan Hasil Utama

*Catatan metodologi:* nilai pembacaan sensor pada skrip E1–E3 merupakan **beban uji sintetis deterministik** (`random.Random(42)`), bukan rekaman sensor lapangan. Seluruh ukuran payload UTF-8, kardinalitas InfluxDB, penggunaan disk TSM/WAL, waktu tulis, dan latensi query pada file CSV adalah **hasil pengukuran aktual**.

### E1 – Beban Jaringan MQTT (Skala 1000 Node, Topik 32 Byte)

| Skenario | Pesan/Hari | Avg Payload (B) | Payload (MB/hari) | Topik+Payload (MB/hari) | Payload 30 Hari (GB) | Hemat Payload vs Baseline |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `raw_10s_json` | 8640000 | 92.83 | 764.8859 | 1028.5578 | 22.4088 | 0.00% |
| `raw_10s_compact` | 8640000 | 50.83 | 418.8166 | 682.4884 | 12.2700 | 45.24% |
| `agg_1m_json` | 1440000 | 128.23 | 176.0988 | 220.0441 | 5.1591 | 76.98% |
| `agg_1m_compact` | 1440000 | 62.23 | 85.4616 | 129.4069 | 2.5038 | 88.83% |

### E2 – Kardinalitas Series InfluxDB (1000 Node x 10 Titik = 10000 Titik, 2 Detik Pasca-Tulis)

| Skema Tag | Series | Waktu Tulis (s) | Data TSM (KiB) | WAL (KiB) | Total (MB) | Rasio vs Good |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `good_location_tags` | 1000 | 0.170 | 1516 | 12 | 1.4922 | 1.00x |
| `bad_msgid_tag` | 10000 | 0.328 | 11560 | 12 | 11.3008 | 7.57x |
| `bad_ts_tag` | 10000 | 0.303 | 10980 | 12 | 10.7344 | 7.19x |

### E3 – Retensi, Downsampling, & Latensi Query 7 Hari (365 Hari, 1 Node, n=20)

| Bucket | Titik | Data TSM (KiB) | WAL (KiB) | Total (MB) | Median (ms) | P95 (ms) | Baris |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `exp_e3_no_ds` | 525600 | 24968 | 220 | 24.5977 | 16.846 | 28.711 | 1009 |
| `exp_e3_ds_1m` | 10070 | 1136 | 40 | 1.1484 | 15.413 | 21.082 | 1008 |
| `exp_e3_ds_1h` | 8760 | 4736 | 220 | 4.8398 | 10.275 | 19.347 | 168 |
| `ds_combined_1m7d_plus_1h1y` | 18830 | 5872 | 260 | 5.9883 | - | - | - |

Gabungan `1m (7 hari) + 1h (1 tahun)` menghemat **75.66%** ruang penyimpanan (4.11x lebih kecil) dan menurunkan jumlah titik sebesar **96.42%** (525600 menjadi 18830 titik).

### Catatan Metodologi & Limitasi (E1–E3)

- **Satuan biner vs desimal:** seluruh kolom `KB`/`MB`/`GB` pada tabel E1–E3 dihitung dengan pembagi berbasis `1024` (sebenarnya **KiB/MiB/GiB**). Contoh untuk 1000 node `raw_10s_json`: `764.8859 MiB` setara `802.04 MB` desimal.
- **Cakupan E1 & format `compact`:** `Topik+Payload` hanya menghitung UTF-8 topik (`32` B) dan *payload*, belum termasuk header protokol MQTT, `PUBACK`, TCP/IP, maupun TLS. Format `compact` CSV hanya dipakai sebagai beban uji simulasi dan belum diproses oleh `ingestor.py` yang menerima JSON.
- **Waktu tulis & *flush* E2:** pengukuran ukuran disk diambil setelah `time.sleep(2)` tanpa pemanggilan *compaction*/*flush* eksplisit, dan `write_time_s` dicatat dari satu kali eksekusi per skema tanpa *warm-up*.
- **Ukuran disk `exp_e3_ds_1h` lebih besar dari `exp_e3_ds_1m`:** meskipun titik `exp_e3_ds_1h` lebih sedikit (`8760` vs `10070`), total disk-nya `4.21x` lebih besar (`4.8398 MiB` vs `1.1484 MiB`). Pada konfigurasi bawaan InfluxDB OSS v2, bucket retensi `7d` (rentang `2` hari–`6` bulan) memakai *shard group duration* `1d`, sedangkan retensi `366d` (di atas `6` bulan) memakai `7d`, sehingga data *sparse* 1 tahun tersebar ke lebih banyak *shard* beserta overhead TSM/WAL-nya.
- **Jendela & *overlap* E3:** `exp_e3_ds_1m` mencakup `6.9931` hari (`10070` titik) karena margin `10` menit untuk mencegah error HTTP 422 pada batas retensi `7d`. Total gabungan `ds_combined_1m7d_plus_1h1y` (`18830` titik) masih memuat tumpang tindih `168` titik per jam selama 7 hari terakhir yang terdapat di kedua bucket.
- **Reproduksibilitas & skema:** skrip E1–E3 dijalankan pada Python `3.14.7` (hasil `sum()` pada Python `< 3.12` dapat selisih `0.1` pada nilai batas pembulatan `.x5` di `e1_agg_1m.csv`). Skrip E2–E3 memakai nama field `pm25` tanpa `seq`, sedangkan `ingestor.py` menulis `pm25_ugm3` dan `seq`.

### Keamanan (Ringkasan Bukti)

- Kredensial unik per klien dan enkripsi TLS port 8883 (`ca.crt`); koneksi plaintext port 1883 dan password salah ditolak broker (`security_test_report.txt`).
- Bukti tangkapan trafik TLS port 8883 tersedia pada `mqtt_tls_8883.pcapng`.
- Pembatasan ACL lintas node dan wildcard subscription ditolak broker (`security_test_report.txt`).
- Proteksi replay pada sisi `ingestor.py` dibuktikan oleh entri `[REPLAY_DROPPED]` di `security.log`.

## Keamanan Repositori

File kredensial (`.env`) dan file state runtime (`vnode_seq.json`, `ingestor_state.json`, `replay_state.json`) dikecualikan melalui `.gitignore` dan tidak diunggah ke repositori ini.
