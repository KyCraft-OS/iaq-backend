import json
import math
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion
from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS


def load_dotenv(path: str = ".env") -> None:
    env_file = Path(path)
    if not env_file.exists():
        return
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_dotenv()

MQTT_HOST = os.environ["MQTT_HOST"]
MQTT_PORT = int(os.environ.get("MQTT_PORT", "8883"))
MQTT_USER = os.environ["MQTT_USER"]
MQTT_PASS = os.environ["MQTT_PASS"]
CA_CERT_PATH = os.environ.get("CA_CERT_PATH", "./ca.crt")
MQTT_TOPIC = "kampus/perpus/#"

INFLUX_URL = os.environ.get("INFLUXDB_URL", "http://localhost:8086")
INFLUX_ORG = os.environ["INFLUXDB_ORG"]
INFLUX_BUCKET = os.environ.get("INFLUXDB_BUCKET_RAW", "iaq_1m")
INFLUX_TOKEN = os.environ["INFLUXDB_TOKEN"]

STATE_FILE = Path("replay_state.json")
SECURITY_LOG_FILE = "security.log"
# Node virtual (mis. Wokwi) yang jam simulasinya bisa tertinggal dari waktu nyata.
# Kosongkan menjadi set() saat node2-rdiskusi sudah memakai ESP32 fisik.
USE_SERVER_TIME_NODES = {"node2-rdiskusi"}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(SECURITY_LOG_FILE, encoding="utf-8"),
    ],
)
log = logging.getLogger("ingestor")


def load_seq_state() -> dict[str, int]:
    if STATE_FILE.exists():
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            return {str(k): int(v) for k, v in data.items()}
        except Exception as exc:
            log.warning("Gagal membaca %s: %s (mulai ulang kosong)", STATE_FILE, exc)
    return {}


def save_seq_state(state: dict[str, int]) -> None:
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(STATE_FILE)


seq_state = load_seq_state()

influx_client = InfluxDBClient(url=INFLUX_URL, token=INFLUX_TOKEN, org=INFLUX_ORG)
write_api = influx_client.write_api(write_options=SYNCHRONOUS)


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code.is_failure:
        log.error("Gagal konek ke broker EMQX: %s", reason_code)
    else:
        log.info("Terhubung ke %s:%d (TLS). Subscribe %s", MQTT_HOST, MQTT_PORT, MQTT_TOPIC)
        client.subscribe(MQTT_TOPIC, qos=1)


def on_disconnect(client, userdata, disconnect_flags, reason_code, properties):
    log.warning("Terputus dari broker: %s", reason_code)


def handle_udara(gedung: str, lantai: str, ruang: str, payload_str: str) -> None:
    try:
        data = json.loads(payload_str)
        if not isinstance(data, dict):
            raise ValueError("payload JSON harus berupa object")

        raw_id = data["id"]
        if not isinstance(raw_id, str) or not raw_id.strip():
            raise ValueError("field 'id' harus berupa string non-kosong")
        node_id = raw_id.strip()

        raw_seq = data["seq"]
        if isinstance(raw_seq, bool):
            raise ValueError("field 'seq' tidak boleh boolean")
        seq = int(raw_seq)

        raw_ts = data.get("ts", 0)
        if isinstance(raw_ts, bool):
            raise ValueError("field 'ts' tidak boleh boolean")
        ts_raw = int(raw_ts)

        def parse_num(key: str) -> float:
            val = data[key]
            if isinstance(val, bool):
                raise ValueError(f"field '{key}' tidak boleh boolean")
            num = float(val)
            if not math.isfinite(num):
                raise ValueError(f"field '{key}' bukan angka finite")
            return num

        co2_avg = parse_num("co2_avg")
        co2_min = parse_num("co2_min")
        co2_max = parse_num("co2_max")
        temp_c = parse_num("t")
        rh_pct = parse_num("rh")
        pm25 = parse_num("pm25") if data.get("pm25") is not None else None
    except Exception as exc:
        log.warning(
            "[SECURITY][MALFORMED] topik=%s/%s/%s err=%s payload=%s",
            gedung, lantai, ruang, exc, payload_str,
        )
        return

    last_seq = seq_state.get(node_id, 0)
    if seq <= last_seq:
        log.warning(
            "[SECURITY][REPLAY_DROPPED] node=%s seq=%d last_seq=%d topik=%s/%s/%s",
            node_id, seq, last_seq, gedung, lantai, ruang,
        )
        return

    if node_id in USE_SERVER_TIME_NODES:
        point_time = datetime.now(tz=timezone.utc)
        point_precision = WritePrecision.MS
        ts_src = "server"
    else:
        ts_epoch = ts_raw if ts_raw >= 1_700_000_000 else int(time.time())
        point_time = datetime.fromtimestamp(ts_epoch, tz=timezone.utc)
        point_precision = WritePrecision.S
        ts_src = "device" if ts_raw >= 1_700_000_000 else "server-fallback"

    point = (
        Point("air_quality")
        .tag("gedung", gedung)
        .tag("lantai", lantai)
        .tag("ruang", ruang)
        .tag("node_id", node_id)
        .field("co2_avg", co2_avg)
        .field("co2_min", co2_min)
        .field("co2_max", co2_max)
        .field("temp_c", temp_c)
        .field("rh_pct", rh_pct)
        .field("seq", seq)
        .time(point_time, write_precision=point_precision)
    )
    if pm25 is not None:
        point = point.field("pm25_ugm3", pm25)

    try:
        write_api.write(bucket=INFLUX_BUCKET, org=INFLUX_ORG, record=point)
        seq_state[node_id] = seq
        save_seq_state(seq_state)
        log.info(
            "[OK] node=%s ruang=%s seq=%d co2_avg=%.1f ts_src=%s",
            node_id, ruang, seq, co2_avg, ts_src,
        )
    except Exception as exc:
        log.error("Gagal menulis ke InfluxDB (seq %d tidak dicatat): %s", seq, exc)


def handle_status(gedung: str, lantai: str, ruang: str, payload_str: str) -> None:
    status_val = payload_str.strip().lower()
    online_int = 1 if status_val == "online" else 0
    point = (
        Point("device_status")
        .tag("gedung", gedung)
        .tag("lantai", lantai)
        .tag("ruang", ruang)
        .field("online", online_int)
        .field("state", status_val)
        .time(datetime.now(tz=timezone.utc), write_precision=WritePrecision.S)
    )
    try:
        write_api.write(bucket=INFLUX_BUCKET, org=INFLUX_ORG, record=point)
        log.info("[STATUS] %s/%s/%s -> %s", gedung, lantai, ruang, status_val)
    except Exception as exc:
        log.error("Gagal menulis status ke InfluxDB: %s", exc)


def on_message(client, userdata, msg):
    parts = msg.topic.split("/")
    if len(parts) != 5 or parts[0] != "kampus":
        log.info("[IGNORED] topik=%s", msg.topic)
        return

    _, gedung, lantai, ruang, suffix = parts
    payload_str = msg.payload.decode("utf-8", errors="replace")

    if suffix == "udara":
        handle_udara(gedung, lantai, ruang, payload_str)
    elif suffix == "status":
        handle_status(gedung, lantai, ruang, payload_str)
    elif suffix == "ack":
        log.info("[ACK] %s -> %s", msg.topic, payload_str)
    else:
        log.info("[OTHER] %s -> %s", msg.topic, payload_str)


def main() -> None:
    if not Path(CA_CERT_PATH).exists():
        raise FileNotFoundError(f"File sertifikat CA tidak ditemukan di {CA_CERT_PATH}")

    mqttc = mqtt.Client(
        callback_api_version=CallbackAPIVersion.VERSION2,
        client_id="ingestor-svc-01",
    )
    mqttc.username_pw_set(MQTT_USER, MQTT_PASS)
    mqttc.tls_set(ca_certs=CA_CERT_PATH)
    mqttc.on_connect = on_connect
    mqttc.on_disconnect = on_disconnect
    mqttc.on_message = on_message

    mqttc.connect(MQTT_HOST, MQTT_PORT, keepalive=30)
    try:
        mqttc.loop_forever()
    except KeyboardInterrupt:
        log.info("Ingestor dihentikan.")
    finally:
        mqttc.disconnect()
        influx_client.close()


if __name__ == "__main__":
    main()