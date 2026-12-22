import argparse
import csv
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


def query_cardinality(query_api, bucket_name: str) -> int:
    flux = (
        'import "influxdata/influxdb"\n'
        f'influxdb.cardinality(bucket: "{bucket_name}", start: time(v: 1))'
    )
    tables = query_api.query(flux)
    for table in tables:
        for record in table.records:
            return int(record.get_value())
    return 0


def build_lines(schema: str, nodes: int, points_per_node: int, end_ts: int, seed: int = 42):
    rng = random.Random(seed)
    lines = []
    start_ts = end_ts - points_per_node * 60
    for n in range(1, nodes + 1):
        gedung = f"g{(n - 1) // 200 + 1}"
        lantai = f"lt{((n - 1) // 50) % 4 + 1}"
        ruang = f"r{n:04d}"
        node_id = f"node-{n:04d}"
        for p in range(points_per_node):
            ts = start_ts + p * 60
            co2_avg = round(max(400.0, rng.gauss(660.0, 25.0)), 1)
            co2_min = round(co2_avg - rng.uniform(5.0, 15.0), 1)
            co2_max = round(co2_avg + rng.uniform(5.0, 15.0), 1)
            temp_c = round(rng.gauss(25.2, 0.5), 1)
            rh_pct = round(min(99.0, max(20.0, rng.gauss(58.0, 2.0))), 1)
            pm25 = round(max(1.0, rng.gauss(12.0, 1.5)), 1)

            if schema == "good_location_tags":
                tags = f"gedung={gedung},lantai={lantai},node_id={node_id},ruang={ruang}"
            elif schema == "bad_msgid_tag":
                tags = f"gedung={gedung},lantai={lantai},msg_id={node_id}-m{p+1},node_id={node_id},ruang={ruang}"
            elif schema == "bad_ts_tag":
                tags = f"gedung={gedung},lantai={lantai},node_id={node_id},ruang={ruang},ts_tag={ts}"
            else:
                raise ValueError(schema)

            fields = (
                f"co2_avg={co2_avg},co2_min={co2_min},co2_max={co2_max},"
                f"temp_c={temp_c},rh_pct={rh_pct},pm25={pm25}"
            )
            lines.append(f"air_quality,{tags} {fields} {ts}")
    return lines


def write_batched(write_api, bucket_name: str, org: str, lines: list[str], chunk_size: int = 5000):
    for i in range(0, len(lines), chunk_size):
        write_api.write(
            bucket=bucket_name, org=org,
            record=lines[i:i + chunk_size],
            write_precision=WritePrecision.S,
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--nodes", type=int, default=1000)
    parser.add_argument("--points-per-node", type=int, default=10)
    parser.add_argument("--container", default="iaq-influxdb")
    parser.add_argument("--cleanup", action="store_true")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    url = env_first(["INFLUX_URL", "INFLUXDB_URL", "INFLUXDB_V2_URL"], "http://localhost:8086")
    org = env_first(["INFLUX_ORG", "INFLUXDB_ORG", "INFLUXDB_V2_ORG"], "kampus-iot")
    token = env_first(["INFLUX_TOKEN", "INFLUXDB_TOKEN", "INFLUXDB_V2_TOKEN"])

    schemas = [
        ("good_location_tags", "exp_e2_good"),
        ("bad_msgid_tag", "exp_e2_bad_msgid"),
        ("bad_ts_tag", "exp_e2_bad_ts"),
    ]
    end_ts = int(time.time()) - 60
    summary_path = OUT_DIR / "e2_summary.csv"
    results = []

    print(f"=== E2 KARDINALITAS | {args.nodes} node x {args.points_per_node} titik ({args.nodes * args.points_per_node} titik/skema) ===")
    try:
        with InfluxDBClient(url=url, token=token, org=org, timeout=60_000) as client:
            buckets_api = client.buckets_api()
            write_api = client.write_api(write_options=SYNCHRONOUS)
            query_api = client.query_api()

            for schema, bname in schemas:
                b = recreate_bucket(buckets_api, org, bname, retention_seconds=7 * 86400)
                lines = build_lines(schema, args.nodes, args.points_per_node, end_ts)
                t0 = time.perf_counter()
                write_batched(write_api, bname, org, lines)
                write_s = time.perf_counter() - t0
                time.sleep(2)

                card = query_cardinality(query_api, bname)
                data_kib, wal_kib, total_kib = bucket_disk_kib(args.container, b.id)
                total_mb = total_kib / 1024

                row = [
                    schema, bname, b.id, args.nodes, args.points_per_node, len(lines),
                    card, f"{write_s:.3f}", data_kib, wal_kib, total_kib, f"{total_mb:.4f}",
                ]
                results.append(row)
                print(
                    f"{schema:20s} | bucket={bname:16s} | series={card:6d} | "
                    f"data={data_kib} KiB + wal={wal_kib} KiB = {total_mb:.4f} MB | write={write_s:.2f}s"
                )

                if args.cleanup:
                    buckets_api.delete_bucket(b)
    except ApiException as e:
        print(f"\n[ERROR InfluxDB HTTP {e.status}] {e.reason}: {e.body}")
        if e.status in (401, 403):
            print("-> Token di .env kemungkinan bukan All Access / Operator Token untuk membuat bucket.")
        raise SystemExit(1)

    with summary_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "schema", "bucket_name", "bucket_id", "nodes", "points_per_node",
            "points_written", "series_cardinality", "write_time_s",
            "data_kib", "wal_kib", "total_kib", "total_mb",
        ])
        w.writerows(results)

    print(f"\nTersimpan: {summary_path}")


if __name__ == "__main__":
    main()