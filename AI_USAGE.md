# Pengungkapan Penggunaan AI Generatif (AI_USAGE.md)

Dokumen ini mencatat penggunaan alat AI generatif selama pengembangan, pengujian, dan dokumentasi repositori `iaq-backend` untuk proyek akhir IoT Topik 3.

## Log Penggunaan

| Tanggal | Alat / Model | Tujuan Penggunaan | File / Artefak Terdampak |
| :--- | :--- | :--- | :--- |
| 2026-12-23 | Gemini | Audit keamanan repositori Git (`.gitignore`, blokir `replay_state.json`, pengecekan kredensial *hardcode*) dan panduan alur `git init`/`commit`/`push`. | `.gitignore`, konfigurasi repo Git |
| 2026-12-23 | Gemini | Analisis sebaran data dari CSV hasil eksperimen E1–E3, pembuatan grafik 300 DPI, dan penyusunan dokumen ringkasan E1–E3. | Grafik `fig_e1`–`fig_e3`, laporan E1–E3 |
| 2026-12-23 | Gemini | Penyusunan draf templat dokumentasi repositori dan pengecualian `.env.example`. | `README.md`, `.env.example`, `AI_USAGE.md`, `.gitignore` |
| 2026-12-23 | Gemini | Panduan konfigurasi *alert rule* Grafana (`Co2 high > 1000 ppm`, *custom recovery threshold* `850` ppm, grup `iaq-Co2-1m`) dan troubleshooting evaluasi serta penanganan *no data/error*. | Konfigurasi *alert rule* Grafana (`grafana/iaq_co2_alert_rule.json`) |
| 2026-12-24 | Gemini | Panduan ekspor dashboard/alert Grafana ke `grafana/`, *cross-check* file backend, perbaikan encoding UTF-8 dan dokumentasi, penyelarasan `.env.example`, serta *patch* validasi payload `handle_udara`. | `grafana/iaq_dashboard.json`, `grafana/iaq_co2_alert_rule.json`, `README.md`, `AI_USAGE.md`, `.env.example`, `ingestor.py` |
| 2026-12-30 | Gemini | Audit keamanan pra-push (`git status`, `git diff ingestor.py`, pemindaian `Select-String`), penggantian `MQTT_PASS` *hardcode* menjadi `os.environ.get`/`getpass` lewat PowerShell, uji sintaks `py_compile`, serta panduan *commit* (`fc22e32`), *push*, dan pembersihan file cadangan sementara. | `node_uji_rlobi.py`, `uji_acl_tolak.py`, `ingestor.py`, `security.log`, `security_test_report.txt`, `experiments/e2_summary.csv`, `experiments/e3_summary.csv`, `experiments/e3_query_timings.csv`, `AI_USAGE.md` |
| 2026-12-30 | Gemini | Peninjauan tangkapan layar bukti laporan (EMQX `Clients`, InfluxDB `Buckets`/`Data Explorer`, Serial Monitor `node2-rkoleksi`), panduan alur *take* demo Skenario 2, dan verifikasi konsistensi `e1_summary.csv` lokal terhadap GitHub. | `experiments/e1_summary.csv`, bukti laporan & demo Skenario 2, `AI_USAGE.md` |
## Pernyataan Integritas & Batasan

1. **Tidak ada data eksperimen fiktif:** seluruh ukuran payload UTF-8, kardinalitas InfluxDB, ukuran disk TSM/WAL, waktu tulis, dan latensi query berasal dari eksekusi skrip aktual pada mesin lokal. Nilai sensor pada E1–E3 dibangkitkan secara deterministik (`random.Random(42)`) sebagai beban uji sintetis dan diungkapkan secara eksplisit di dokumentasi maupun laporan.
2. **Tidak ada referensi fiktif:** seluruh klaim teknis dan rujukan pustaka pada laporan akhir diverifikasi secara manual dari sumber asli.
3. **Verifikasi & pemahaman penuh:** setiap kode, konfigurasi, dan teks berbantuan AI telah diperiksa, dijalankan ulang, dan dipahami oleh pemilik proyek sebelum diunggah ke repositori.
4. **Pengungkapan pada Paper IEEE:** ringkasan penggunaan AI (nama alat/versi, bagian yang dibantu, dan cara penggunaannya) juga dicantumkan pada bagian *Acknowledgments* paper akhir.