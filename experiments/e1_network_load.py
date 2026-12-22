import csv
import json
import random
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent
NODE_ID = "node2-rkoleksi"
TOPIC = "kampus/perpus/lt2/rkoleksi/udara"
TOPIC_BYTES = len(TOPIC.encode("utf-8"))

SECONDS_PER_DAY = 86400
RAW_INTERVAL_S = 10
AGG_WINDOW_S = 60
SAMPLES_PER_WINDOW = AGG_WINDOW_S // RAW_INTERVAL_S
RAW_COUNT = SECONDS_PER_DAY // RAW_INTERVAL_S       # 8640
AGG_COUNT = SECONDS_PER_DAY // AGG_WINDOW_S         # 1440


def generate_day(seed: int = 42):
    rng = random.Random(seed)
    base_ts = 1797700000  # epoch referensi deterministik

    raw_rows = []
    agg_rows = []

    for m in range(AGG_COUNT):
        co2_vals, t_vals, rh_vals, pm_vals = [], [], [], []
        for s in range(SAMPLES_PER_WINDOW):
            idx = m * SAMPLES_PER_WINDOW + s
            ts = base_ts + idx * RAW_INTERVAL_S
            co2 = round(max(400.0, rng.gauss(660.0, 22.0)), 1)
            temp = round(rng.gauss(25.2, 0.4), 1)
            rh = round(min(99.0, max(20.0, rng.gauss(58.0, 1.5))), 1)
            pm25 = round(max(1.0, rng.gauss(12.0, 1.2)), 1)

            raw_rows.append((idx + 1, ts, co2, temp, rh, pm25))
            co2_vals.append(co2)
            t_vals.append(temp)
            rh_vals.append(rh)
            pm_vals.append(pm25)

        agg_ts = base_ts + (m + 1) * AGG_WINDOW_S
        agg_rows.append((
            m + 1,
            agg_ts,
            round(sum(co2_vals) / len(co2_vals), 1),
            min(co2_vals),
            max(co2_vals),
            round(sum(t_vals) / len(t_vals), 1),
            round(sum(rh_vals) / len(rh_vals), 1),
            round(sum(pm_vals) / len(pm_vals), 1),
        ))

    return raw_rows, agg_rows


def main():
    raw_rows, agg_rows = generate_day()

    scenarios = {
        "raw_10s_json": {"msgs": 0, "payload_bytes": 0, "topic_payload_bytes": 0},
        "raw_10s_compact": {"msgs": 0, "payload_bytes": 0, "topic_payload_bytes": 0},
        "agg_1m_json": {"msgs": 0, "payload_bytes": 0, "topic_payload_bytes": 0},
        "agg_1m_compact": {"msgs": 0, "payload_bytes": 0, "topic_payload_bytes": 0},
    }

    with (OUT_DIR / "e1_raw_10s.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["seq", "ts", "co2", "t", "rh", "pm25", "json_bytes", "compact_bytes"])
        for seq, ts, co2, t, rh, pm25 in raw_rows:
            j = json.dumps(
                {"id": NODE_ID, "seq": seq, "ts": ts, "co2": co2, "t": t, "rh": rh, "pm25": pm25},
                separators=(",", ":"),
            )
            c = f"{NODE_ID},{seq},{ts},{co2},{t},{rh},{pm25}"
            jb, cb = len(j.encode("utf-8")), len(c.encode("utf-8"))
            w.writerow([seq, ts, co2, t, rh, pm25, jb, cb])

            scenarios["raw_10s_json"]["msgs"] += 1
            scenarios["raw_10s_json"]["payload_bytes"] += jb
            scenarios["raw_10s_json"]["topic_payload_bytes"] += TOPIC_BYTES + jb
            scenarios["raw_10s_compact"]["msgs"] += 1
            scenarios["raw_10s_compact"]["payload_bytes"] += cb
            scenarios["raw_10s_compact"]["topic_payload_bytes"] += TOPIC_BYTES + cb

    with (OUT_DIR / "e1_agg_1m.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "seq", "ts", "co2_avg", "co2_min", "co2_max", "t", "rh", "pm25",
            "json_bytes", "compact_bytes",
        ])
        for seq, ts, co2_avg, co2_min, co2_max, t, rh, pm25 in agg_rows:
            j = json.dumps(
                {
                    "id": NODE_ID, "seq": seq, "ts": ts,
                    "co2_avg": co2_avg, "co2_min": co2_min, "co2_max": co2_max,
                    "t": t, "rh": rh, "pm25": pm25,
                },
                separators=(",", ":"),
            )
            c = f"{NODE_ID},{seq},{ts},{co2_avg},{co2_min},{co2_max},{t},{rh},{pm25}"
            jb, cb = len(j.encode("utf-8")), len(c.encode("utf-8"))
            w.writerow([seq, ts, co2_avg, co2_min, co2_max, t, rh, pm25, jb, cb])

            scenarios["agg_1m_json"]["msgs"] += 1
            scenarios["agg_1m_json"]["payload_bytes"] += jb
            scenarios["agg_1m_json"]["topic_payload_bytes"] += TOPIC_BYTES + jb
            scenarios["agg_1m_compact"]["msgs"] += 1
            scenarios["agg_1m_compact"]["payload_bytes"] += cb
            scenarios["agg_1m_compact"]["topic_payload_bytes"] += TOPIC_BYTES + cb

    baseline_bytes = scenarios["raw_10s_json"]["payload_bytes"]
    summary_path = OUT_DIR / "e1_summary.csv"
    with summary_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "skenario", "node_count", "msgs_per_day", "avg_payload_bytes_per_msg",
            "payload_bytes_per_day", "payload_kb_per_day", "payload_mb_per_day",
            "topic_plus_payload_mb_per_day", "payload_gb_per_30d", "saving_vs_raw_json_pct",
        ])
        print(f"=== E1 BEBAN JARINGAN (topik={TOPIC}, panjang={TOPIC_BYTES} byte) ===")
        for name, st in scenarios.items():
            avg_b = st["payload_bytes"] / st["msgs"]
            saving = (1.0 - st["payload_bytes"] / baseline_bytes) * 100.0
            for nodes in (1, 100, 1000):
                msgs = st["msgs"] * nodes
                pbytes = st["payload_bytes"] * nodes
                tpbytes = st["topic_payload_bytes"] * nodes
                kb_day = pbytes / 1024
                mb_day = pbytes / (1024 ** 2)
                tp_mb_day = tpbytes / (1024 ** 2)
                gb_30d = (pbytes * 30) / (1024 ** 3)
                w.writerow([
                    name, nodes, msgs, f"{avg_b:.2f}",
                    pbytes, f"{kb_day:.2f}", f"{mb_day:.4f}",
                    f"{tp_mb_day:.4f}", f"{gb_30d:.4f}", f"{saving:.2f}",
                ])
                if nodes in (1, 1000):
                    print(
                        f"{name:16s} | {nodes:4d} node | {msgs:8d} msg/hari | "
                        f"avg={avg_b:6.2f} B | payload={mb_day:8.4f} MB/hari | hemat={saving:5.2f}%"
                    )

    print(f"\nTersimpan: {summary_path}, e1_raw_10s.csv, e1_agg_1m.csv")


if __name__ == "__main__":
    main()