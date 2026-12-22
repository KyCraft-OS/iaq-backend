import argparse
import csv
import math
import os
import random
import subprocess
import time
from pathlib import Path

from influxdb_client import BucketRetentionRules, InfluxDBClient, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS
from influxdb_client.rest import ApiException

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = Path(__file__).resolve().parent


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def env_first(keys: list[str], default: str | None = None) -> str:
    for k in keys:
        if os.environ.get(k):
            return os.environ[k]
    if default is not None:
        return default
    raise KeyError(f"Tidak menemukan satu pun key {keys} di .env")


def recreate_bucket(buckets_api, org: str, name: str, retention_seconds: int):
    existing = buckets_api.find_bucket_by_name(name)
    if existing:
        buckets_api.delete_bucket(existing)
        time.sleep(0.5)
    rules = BucketRetentionRules(type="expire", every_seconds=retention_seconds)
    return buckets_api.create_bucket(bucket_name=name, retention_rules=rules, org=org)


def bucket_disk_kib(container: str, bucket_id: str) -> tuple[int, int, int]:
    cmd = (
        f"data=$(du -sk /var/lib/influxdb2/engine/data/{bucket_id} 2>/dev/null | cut -f1); "
        f"wal=$(du -sk /var/lib/influxdb2/engine/wal/{bucket_id} 2>/dev/null | cut -f1); "
        f"echo ${{data:-0}} ${{wal:-0}}"
    )
    res = subprocess.run(
        ["docker", "exec", container, "sh", "-c", cmd],
        capture_output=True, text=True, check=False,
    )
    if res.returncode != 0:
        return 0, 0, 0
    parts = res.stdout.strip().split()
    data_kib = int(parts[0]) if len(parts) > 0 and parts[0].isdigit() else 0
    wal_kib = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    return data_kib, wal_kib, data_kib + wal_kib


def percentile(values: list[float], p: float) -> float:
    s = sorted(values)
    if not s:
        return 0.0
    k = (len(s) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return s[int(k)]
    return s[f] + (s[c] - s[f]) * (k - f)


def generate_and_write(write_api, org: str, days: int, nodes: int, end_ts: int):
    rng = random.Random(42)
    total_minutes = days * 1440
    # Sisakan margin 10 menit di dalam jendela retensi 7 hari agar tidak kena HTTP 422
    recent_minutes = min(total_minutes, 7 * 1440 - 10)
    start_ts = end_ts - total_minutes * 60
    cutoff_7d = end_ts - recent_minutes * 60

    counts = {"exp_e3_no_ds": 0, "exp_e3_ds_1m": 0, "exp_e3_ds_1h": 0}
    buf_no_ds, buf_1m, buf_1h = [], [], []
    chunk = 10000

    for n in range(1, nodes + 1):
        tags = f"gedung=perpus,lantai=lt2,node_id=node-{n:02d},ruang=r{n:02d}"
        hr_sum = {"co2": 0.0, "co2_min": 1e9, "co2_max": -1e9, "t": 0.0, "rh": 0.0, "pm": 0.0, "cnt": 0}

        for m in range(total_minutes):
            ts = start_ts + m * 60
            co2_avg = round(max(400.0, rng.gauss(660.0, 25.0)), 1)
            co2_min = round(co2_avg - rng.uniform(5.0, 15.0), 1)
            co2_max = round(co2_avg + rng.uniform(5.0, 15.0), 1)
            temp_c = round(rng.gauss(25.2, 0.5), 1)
            rh_pct = round(min(99.0, max(20.0, rng.gauss(58.0, 2.0))), 1)
            pm25 = round(max(1.0, rng.gauss(12.0, 1.5)), 1)

            line = (
                f"air_quality,{tags} "
                f"co2_avg={co2_avg},co2_min={co2_min},co2_max={co2_max},"
                f"temp_c={temp_c},rh_pct={rh_pct},pm25={pm25} {ts}"
            )
            buf_no_ds.append(line)
            if ts >= cutoff_7d:
                buf_1m.append(line)

            hr_sum["co2"] += co2_avg
            hr_sum["co2_min"] = min(hr_sum["co2_min"], co2_min)
            hr_sum["co2_max"] = max(hr_sum["co2_max"], co2_max)
            hr_sum["t"] += temp_c
            hr_sum["rh"] += rh_pct
            hr_sum["pm"] += pm25
            hr_sum["cnt"] += 1

            if (m + 1) % 60 == 0:
                c = hr_sum["cnt"]
                line_h = (
                    f"air_quality,{tags} "
                    f"co2_avg={hr_sum['co2']/c:.2f},co2_min={hr_sum['co2_min']:.1f},"
                    f"co2_max={hr_sum['co2_max']:.1f},temp_c={hr_sum['t']/c:.2f},"
                    f"rh_pct={hr_sum['rh']/c:.2f},pm25={hr_sum['pm']/c:.2f} {ts}"
                )
                buf_1h.append(line_h)
                hr_sum = {"co2": 0.0, "co2_min": 1e9, "co2_max": -1e9, "t": 0.0, "rh": 0.0, "pm": 0.0, "cnt": 0}

            if len(buf_no_ds) >= chunk:
                write_api.write(bucket="exp_e3_no_ds", org=org, record=buf_no_ds, write_precision=WritePrecision.S)
                counts["exp_e3_no_ds"] += len(buf_no_ds)
                buf_no_ds.clear()
                print(f"  progres no_ds: {counts['exp_e3_no_ds']} / {total_minutes * nodes} titik...", end="\r")

            if len(buf_1m) >= chunk:
                write_api.write(bucket="exp_e3_ds_1m", org=org, record=buf_1m, write_precision=WritePrecision.S)
                counts["exp_e3_ds_1m"] += len(buf_1m)
                buf_1m.clear()

            if len(buf_1h) >= chunk:
                write_api.write(bucket="exp_e3_ds_1h", org=org, record=buf_1h, write_precision=WritePrecision.S)
                counts["exp_e3_ds_1h"] += len(buf_1h)
                buf_1h.clear()

    if buf_no_ds:
        write_api.write(bucket="exp_e3_no_ds", org=org, record=buf_no_ds, write_precision=WritePrecision.S)
        counts["exp_e3_no_ds"] += len(buf_no_ds)
    if buf_1m:
        write_api.write(bucket="exp_e3_ds_1m", org=org, record=buf_1m, write_precision=WritePrecision.S)
        counts["exp_e3_ds_1m"] += len(buf_1m)
    if buf_1h:
        write_api.write(bucket="exp_e3_ds_1h", org=org, record=buf_1h, write_precision=WritePrecision.S)
        counts["exp_e3_ds_1h"] += len(buf_1h)

    print("")
    return counts


def bench_query(query_api, bucket_name: str, iterations: int):
    flux = (
        f'from(bucket: "{bucket_name}")\n'
        '  |> range(start: -7d)\n'
        '  |> filter(fn: (r) => r["_measurement"] == "air_quality" and r["_field"] == "co2_avg")\n'
        '  |> aggregateWindow(every: 10m, fn: mean, createEmpty: false)\n'
        '  |> yield(name: "mean")'
    )
    # 1 kali warm-up
    query_api.query(flux)

    latencies = []
    rows_last = 0
    for _ in range(iterations):
        t0 = time.perf_counter()
        tables = query_api.query(flux)
        rows = sum(len(t.records) for t in tables)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(dt_ms)
        rows_last = rows
    return latencies, rows_last


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=365)
    parser.add_argument("--nodes", type=int, default=1)
    parser.add_argument("--iterations", type=int, default=20)
    parser.add_argument("--container", default="iaq-influxdb")
    parser.add_argument("--cleanup", action="store_true")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    url = env_first(["INFLUX_URL", "INFLUXDB_URL", "INFLUXDB_V2_URL"], "http://localhost:8086")
    org = env_first(["INFLUX_ORG", "INFLUXDB_ORG", "INFLUXDB_V2_ORG"], "kampus-iot")
    token = env_first(["INFLUX_TOKEN", "INFLUXDB_TOKEN", "INFLUXDB_V2_TOKEN"])

    end_ts = int(time.time()) - 60
    print(f"=== E3 RETENTION & QUERY | {args.days} hari, {args.nodes} node, {args.iterations} iterasi query 7d ===")

    try:
        with InfluxDBClient(url=url, token=token, org=org, timeout=120_000) as client:
            buckets_api = client.buckets_api()
            write_api = client.write_api(write_options=SYNCHRONOUS)
            query_api = client.query_api()

            b_no_ds = recreate_bucket(buckets_api, org, "exp_e3_no_ds", (args.days + 1) * 86400)
            b_1m = recreate_bucket(buckets_api, org, "exp_e3_ds_1m", 7 * 86400)
            b_1h = recreate_bucket(buckets_api, org, "exp_e3_ds_1h", (args.days + 1) * 86400)

            t0 = time.perf_counter()
            counts = generate_and_write(write_api, org, args.days, args.nodes, end_ts)
            print(f"Penulisan selesai dalam {time.perf_counter() - t0:.2f}s: {counts}")
            time.sleep(3)

            disk = {}
            for name, b in [("exp_e3_no_ds", b_no_ds), ("exp_e3_ds_1m", b_1m), ("exp_e3_ds_1h", b_1h)]:
                disk[name] = bucket_disk_kib(args.container, b.id)

            timings_rows = []
            summary_rows = []
            for name in ("exp_e3_no_ds", "exp_e3_ds_1m", "exp_e3_ds_1h"):
                lat, rows_ret = bench_query(query_api, name, args.iterations)
                med = percentile(lat, 50)
                p95 = percentile(lat, 95)
                dk, wk, tk = disk[name]
                mb = tk / 1024
                for idx, ms in enumerate(lat, 1):
                    timings_rows.append([name, idx, f"{ms:.3f}", rows_ret])
                summary_rows.append([
                    name, counts[name], dk, wk, tk, f"{mb:.4f}",
                    f"{med:.3f}", f"{p95:.3f}", f"{min(lat):.3f}", f"{max(lat):.3f}", rows_ret,
                ])
                print(
                    f"{name:14s} | titik={counts[name]:6d} | disk={mb:7.4f} MB (data={dk} KiB, wal={wk} KiB) | "
                    f"7d median={med:7.2f} ms | p95={p95:7.2f} ms | rows={rows_ret}"
                )

            no_ds_kib = disk["exp_e3_no_ds"][2]
            ds_total_kib = disk["exp_e3_ds_1m"][2] + disk["exp_e3_ds_1h"][2]
            saving_pct = (1.0 - ds_total_kib / no_ds_kib) * 100.0 if no_ds_kib > 0 else 0.0
            print(
                f"\nTotal downsampling (1m 7d + 1h 1y) = {ds_total_kib/1024:.4f} MB vs "
                f"tanpa downsampling = {no_ds_kib/1024:.4f} MB -> hemat {saving_pct:.2f}%"
            )

            summary_rows.append([
                "ds_combined_1m7d_plus_1h1y",
                counts["exp_e3_ds_1m"] + counts["exp_e3_ds_1h"],
                disk["exp_e3_ds_1m"][0] + disk["exp_e3_ds_1h"][0],
                disk["exp_e3_ds_1m"][1] + disk["exp_e3_ds_1h"][1],
                ds_total_kib,
                f"{ds_total_kib/1024:.4f}",
                "", "", "", "", "",
            ])

            if args.cleanup:
                for b in (b_no_ds, b_1m, b_1h):
                    buckets_api.delete_bucket(b)
    except ApiException as e:
        print(f"\n[ERROR InfluxDB HTTP {e.status}] {e.reason}: {e.body}")
        if e.status in (401, 403):
            print("-> Token di .env kemungkinan bukan All Access / Operator Token untuk membuat bucket.")
        raise SystemExit(1)

    with (OUT_DIR / "e3_query_timings.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["bucket", "iteration", "query_time_ms", "rows_returned"])
        w.writerows(timings_rows)

    with (OUT_DIR / "e3_summary.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "bucket", "points_written", "data_kib", "wal_kib", "total_kib", "total_mb",
            "query_7d_median_ms", "query_7d_p95_ms", "query_7d_min_ms", "query_7d_max_ms", "rows_returned",
        ])
        w.writerows(summary_rows)

    print(f"\nTersimpan: {OUT_DIR / 'e3_summary.csv'}, {OUT_DIR / 'e3_query_timings.csv'}")


if __name__ == "__main__":
    main()