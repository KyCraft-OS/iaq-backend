import json
import os
import socket
import threading
import time
from datetime import datetime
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
NODE1_USER = os.environ.get("NODE1_USER", "node1-rbaca")
NODE1_PASS = os.environ.get("NODE1_PASS", "")

TOPIC_NODE1_UDARA = "kampus/perpus/lt1/rbaca/udara"
TOPIC_NODE2_UDARA = "kampus/perpus/lt2/rkoleksi/udara"
TOPIC_WILDCARD = "kampus/perpus/#"

SEQ_FILE = Path("vnode_seq.json")
REPORT_FILE = Path("security_test_report.txt")
report_lines: list[str] = []


def log(msg: str) -> None:
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{stamp}] {msg}"
    print(line)
    report_lines.append(line)


def next_seq(node_id: str) -> int:
    data = {}
    if SEQ_FILE.exists():
        try:
            data = json.loads(SEQ_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    current = int(data.get(node_id, 0)) + 1
    data[node_id] = current
    SEQ_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return current


def make_client(client_id: str, username: str | None = None, password: str | None = None) -> mqtt.Client:
    c = mqtt.Client(
        callback_api_version=CallbackAPIVersion.VERSION2,
        client_id=client_id,
        protocol=mqtt.MQTTv5,
    )
    if username is not None:
        c.username_pw_set(username, password)
    c.tls_set(ca_certs=CA_CERT_PATH)
    c.reconnect_delay_set(min_delay=60, max_delay=120)
    return c


def test_auth_reject(label: str, client_id: str, username: str | None, password: str | None) -> None:
    done = threading.Event()
    result = {"rc": None}

    def on_connect(client, userdata, flags, reason_code, properties):
        result["rc"] = reason_code
        done.set()

    c = make_client(client_id, username, password)
    c.on_connect = on_connect
    try:
        c.connect(MQTT_HOST, MQTT_PORT, keepalive=15, clean_start=True)
        c.loop_start()
        if not done.wait(timeout=8):
            log(f"[WARN] {label}: timeout menunggu CONNACK")
        elif result["rc"].is_failure:
            log(f"[PASS] {label}: DITOLAK broker ({result['rc']}, code={result['rc'].value})")
        else:
            log(f"[FAIL] {label}: DITERIMA broker ({result['rc']}) -> cek Authentication EMQX!")
    except Exception as exc:
        log(f"[PASS/ERR] {label}: gagal konek ({exc})")
    finally:
        c.disconnect()
        c.loop_stop()


def test_plaintext_port_1883() -> None:
    try:
        with socket.create_connection((MQTT_HOST, 1883), timeout=5):
            log("[FAIL] Uji 1c (Port 1883 plaintext): TERBUKA! Pastikan hanya port TLS 8883 yang aktif.")
    except (OSError, TimeoutError) as exc:
        log(f"[PASS] Uji 1c (Port 1883 plaintext): DITOLAK/TERTUTUP ({type(exc).__name__})")


def test_acl_publish(label: str, username: str, password: str, target_topic: str) -> None:
    conn_ev = threading.Event()
    pub_ev = threading.Event()
    disc_ev = threading.Event()
    state = {"conn_rc": None, "pub_rc": None, "disc_rc": None}

    def on_connect(client, userdata, flags, reason_code, properties):
        state["conn_rc"] = reason_code
        conn_ev.set()

    def on_publish(client, userdata, mid, reason_code, properties):
        state["pub_rc"] = reason_code
        pub_ev.set()

    def on_disconnect(client, userdata, disconnect_flags, reason_code, properties):
        state["disc_rc"] = reason_code
        disc_ev.set()

    c = make_client(username, username, password)
    c.on_connect = on_connect
    c.on_publish = on_publish
    c.on_disconnect = on_disconnect
    try:
        c.connect(MQTT_HOST, MQTT_PORT, keepalive=15, clean_start=True)
        c.loop_start()
        if not conn_ev.wait(timeout=8) or state["conn_rc"].is_failure:
            log(f"[WARN] {label}: gagal konek dengan akun {username} ({state['conn_rc']})")
            return

        payload = json.dumps({"id": username, "seq": 999999, "ts": int(time.time()), "test": "acl"})
        info = c.publish(target_topic, payload, qos=1, retain=False)
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            log(f"[PASS] {label}: publish ditolak sisi klien (rc={info.rc})")
            return

        deadline = time.time() + 5
        while time.time() < deadline and not pub_ev.is_set() and not disc_ev.is_set():
            time.sleep(0.1)

        if pub_ev.is_set():
            rc = state["pub_rc"]
            if rc.is_failure:
                log(f"[PASS] {label}: PUBACK DITOLAK broker ({rc}, code={rc.value}) pada {target_topic}")
            else:
                log(f"[FAIL] {label}: DIIZINKAN ({rc}) pada {target_topic} -> cek aturan ACL & Deny All #!")
        elif disc_ev.is_set():
            log(f"[PASS] {label}: DIPUTUS broker ({state['disc_rc']}) saat publish ke {target_topic}")
        else:
            log(f"[WARN] {label}: tidak ada PUBACK dalam 5 detik. Cek log ingestor.py untuk memastikan pesan tidak masuk.")
    finally:
        c.disconnect()
        c.loop_stop()


def test_acl_subscribe(label: str, username: str, password: str, target_topic: str) -> None:
    conn_ev = threading.Event()
    sub_ev = threading.Event()
    disc_ev = threading.Event()
    state = {"conn_rc": None, "sub_rcs": None, "disc_rc": None}

    def on_connect(client, userdata, flags, reason_code, properties):
        state["conn_rc"] = reason_code
        conn_ev.set()

    def on_subscribe(client, userdata, mid, reason_code_list, properties):
        state["sub_rcs"] = reason_code_list
        sub_ev.set()

    def on_disconnect(client, userdata, disconnect_flags, reason_code, properties):
        state["disc_rc"] = reason_code
        disc_ev.set()

    c = make_client(username, username, password)
    c.on_connect = on_connect
    c.on_subscribe = on_subscribe
    c.on_disconnect = on_disconnect
    try:
        c.connect(MQTT_HOST, MQTT_PORT, keepalive=15, clean_start=True)
        c.loop_start()
        if not conn_ev.wait(timeout=8) or state["conn_rc"].is_failure:
            log(f"[WARN] {label}: gagal konek dengan akun {username} ({state['conn_rc']})")
            return

        c.subscribe(target_topic, qos=1)
        deadline = time.time() + 5
        while time.time() < deadline and not sub_ev.is_set() and not disc_ev.is_set():
            time.sleep(0.1)

        if sub_ev.is_set():
            rcs = state["sub_rcs"]
            if all(rc.is_failure for rc in rcs):
                desc = ", ".join(f"{rc} (code={rc.value})" for rc in rcs)
                log(f"[PASS] {label}: SUBACK DITOLAK broker ({desc}) pada {target_topic}")
            else:
                desc = ", ".join(str(rc) for rc in rcs)
                log(f"[FAIL] {label}: SUBSCRIBE DIIZINKAN ({desc}) pada {target_topic} -> cek aturan ACL!")
        elif disc_ev.is_set():
            log(f"[PASS] {label}: DIPUTUS broker ({state['disc_rc']}) saat subscribe ke {target_topic}")
        else:
            log(f"[WARN] {label}: timeout menunggu SUBACK pada {target_topic}")
    finally:
        c.disconnect()
        c.loop_stop()


def test_replay() -> None:
    conn_ev = threading.Event()
    state = {"conn_rc": None}

    def on_connect(client, userdata, flags, reason_code, properties):
        state["conn_rc"] = reason_code
        conn_ev.set()

    c = make_client(VNODE_USER, VNODE_USER, VNODE_PASS)
    c.on_connect = on_connect
    try:
        c.connect(MQTT_HOST, MQTT_PORT, keepalive=15, clean_start=True)
        c.loop_start()
        if not conn_ev.wait(timeout=8) or state["conn_rc"].is_failure:
            log(f"[WARN] Uji 3 (Replay): gagal konek sebagai {VNODE_USER} ({state['conn_rc']})")
            return

        fresh_seq = next_seq(VNODE_USER)
        base_ts = int(time.time())
        baseline = {
            "id": VNODE_USER,
            "seq": fresh_seq,
            "ts": base_ts,
            "co2_avg": 650.0,
            "co2_min": 640.0,
            "co2_max": 660.0,
            "t": 25.0,
            "rh": 58.0,
            "pm25": 12.0,
        }
        info = c.publish(TOPIC_NODE2_UDARA, json.dumps(baseline), qos=1, retain=False)
        info.wait_for_publish(timeout=5)
        log(f"[INFO] Uji 3a (Baseline valid terkirim): seq={fresh_seq} ts={base_ts}")
        time.sleep(2)

        # Replay 1: salinan persis (seq sama)
        info = c.publish(TOPIC_NODE2_UDARA, json.dumps(baseline), qos=1, retain=False)
        info.wait_for_publish(timeout=5)
        log(f"[SENT] Uji 3b (Replay duplikat): seq={fresh_seq} ts={base_ts} -> cek penolakan di ingestor.py / security.log")
        time.sleep(1)

        # Replay 2: seq lebih kecil
        old_seq = max(1, fresh_seq - 1)
        old_payload = dict(baseline, seq=old_seq, ts=base_ts - 120)
        info = c.publish(TOPIC_NODE2_UDARA, json.dumps(old_payload), qos=1, retain=False)
        info.wait_for_publish(timeout=5)
        log(f"[SENT] Uji 3c (Replay seq lama): seq={old_seq} ts={base_ts - 120} -> cek penolakan di ingestor.py / security.log")
    finally:
        c.disconnect()
        c.loop_stop()


def main() -> None:
    log(f"=== UJI KEAMANAN TABEL 1 | Broker: {MQTT_HOST}:{MQTT_PORT} (TLS) ===")

    # Uji 1: Identitas unik & kanal aman
    test_auth_reject("Uji 1a (Anonim tanpa kredensial)", "anon-test-01", None, None)
    test_auth_reject("Uji 1b (Password salah)", "wrongpw-test-01", VNODE_USER, "password-salah-uji")
    test_plaintext_port_1883()

    # Uji 2: Otorisasi topik (ACL)
    test_acl_publish("Uji 2a (node2 publish ke topik node1)", VNODE_USER, VNODE_PASS, TOPIC_NODE1_UDARA)
    if NODE1_PASS and NODE1_PASS != "GantiPasswordNode1RbacaKamu":
        test_acl_publish("Uji 2b (node1 publish ke topik node2)", NODE1_USER, NODE1_PASS, TOPIC_NODE2_UDARA)
    else:
        log("[SKIP] Uji 2b (node1 publish ke topik node2): NODE1_PASS belum diisi di .env")
    test_acl_subscribe("Uji 2c (node2 subscribe wildcard)", VNODE_USER, VNODE_PASS, TOPIC_WILDCARD)

    # Uji 3: Proteksi replay (divalidasi oleh ingestor.py)
    test_replay()

    log("=== SELESAI ===")
    REPORT_FILE.write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    print(f"\nLaporan tersimpan ke: {REPORT_FILE.resolve()}")


if __name__ == "__main__":
    main()