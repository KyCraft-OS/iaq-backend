import argparse
import json
import os
import random
import threading
import time
from pathlib import Path

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion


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
CA_CERT_PATH = os.environ.get("CA_CERT_PATH", "./ca.crt")
VNODE_USER = os.environ.get("VNODE_USER", "node2-rkoleksi")
VNODE_PASS = os.environ["VNODE_PASS"]

NODE_ID = VNODE_USER
TOPIC_BASE = "kampus/perpus/lt2/rkoleksi"
TOPIC_UDARA = f"{TOPIC_BASE}/udara"
TOPIC_STATUS = f"{TOPIC_BASE}/status"
SEQ_FILE = Path("vnode_seq.json")

connected = threading.Event()


def next_seq() -> int:
    current = 0
    if SEQ_FILE.exists():
        try:
            current = int(json.loads(SEQ_FILE.read_text(encoding="utf-8")).get(NODE_ID, 0))
        except Exception:
            current = 0
    current += 1
    SEQ_FILE.write_text(json.dumps({NODE_ID: current}, indent=2), encoding="utf-8")
    return current


def build_payload(spike: bool) -> dict:
    base_co2 = 1180.0 if spike else 660.0
    samples = [max(400.0, base_co2 + random.gauss(0, 18)) for _ in range(6)]
    return {
        "id": NODE_ID,
        "seq": next_seq(),
        "ts": int(time.time()),
        "co2_avg": round(sum(samples) / len(samples), 1),
        "co2_min": round(min(samples), 1),
        "co2_max": round(max(samples), 1),
        "t": round(25.2 + random.gauss(0, 0.3), 1),
        "rh": round(57.5 + random.gauss(0, 1.0), 1),
        "pm25": round(max(1.0, 13.0 + random.gauss(0, 1.5)), 1),
    }


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code.is_failure:
        print(f"[ERR] Gagal konek: {reason_code}")
    else:
        print(f"[OK] Terhubung ke {MQTT_HOST}:{MQTT_PORT} sebagai {NODE_ID}")
        client.publish(TOPIC_STATUS, "online", qos=1, retain=True)
        connected.set()


def on_disconnect(client, userdata, disconnect_flags, reason_code, properties):
    print(f"[DISC] Terputus: {reason_code}")


def on_publish(client, userdata, mid, reason_code, properties):
    if reason_code.is_failure:
        print(f"[PUB FAIL] mid={mid} reason={reason_code}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--interval", type=int, default=60, help="Interval kirim (detik)")
    parser.add_argument("--spike", action="store_true", help="Simulasi CO2 tinggi >1000 ppm")
    parser.add_argument("--count", type=int, default=0, help="Jumlah pesan (0 = terus menerus)")
    args = parser.parse_args()

    client = mqtt.Client(
        callback_api_version=CallbackAPIVersion.VERSION2,
        client_id=NODE_ID,
        protocol=mqtt.MQTTv5,
    )
    client.username_pw_set(VNODE_USER, VNODE_PASS)
    client.tls_set(ca_certs=CA_CERT_PATH)
    client.will_set(TOPIC_STATUS, payload="offline", qos=1, retain=True)
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_publish = on_publish

    client.connect(MQTT_HOST, MQTT_PORT, keepalive=30, clean_start=True)
    client.loop_start()

    if not connected.wait(timeout=10):
        print("[ERR] Timeout menunggu koneksi ke broker. Cek VNODE_USER/VNODE_PASS dan ACL.")
        client.disconnect()
        client.loop_stop()
        return

    sent = 0
    try:
        while args.count == 0 or sent < args.count:
            payload = build_payload(args.spike)
            info = client.publish(TOPIC_UDARA, json.dumps(payload), qos=1, retain=False)
            info.wait_for_publish(timeout=5)
            print(f"[PUB] {TOPIC_UDARA} -> {payload}")
            sent += 1
            if args.count == 0 or sent < args.count:
                time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nMenghentikan node virtual...")
        off_info = client.publish(TOPIC_STATUS, "offline", qos=1, retain=True)
        off_info.wait_for_publish(timeout=3)
    finally:
        client.disconnect()
        client.loop_stop()


if __name__ == "__main__":
    main()