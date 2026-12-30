import json
import time
import paho.mqtt.client as mqtt

BROKER = "nc2131c1.ala.asia-southeast1.emqxsl.com"
PORT = 8883
CA_FILE = "ca.crt"  # file TLS dari broker EMQX

MQTT_USER = "node1-rbaca"  
import os
from getpass import getpass
MQTT_PASS = os.environ.get('MQTT_PASS') or getpass('MQTT Password: ')
CLIENT_ID = "node1-rbaca-uji-acl"

TARGET_TOPIC = "kampus/perpus/lt2/rkoleksi/udara"  

def on_connect(client, userdata, flags, reason_code, properties):
    print(f"[CONNECT] {MQTT_USER} -> {reason_code}")

def on_publish(client, userdata, mid, reason_code, properties):
    status = "DITOLAK BROKER" if reason_code.is_failure else "DITERIMA"
    print(f"[PUBACK] mid={mid} status={status} reason_code={reason_code}")

client = mqtt.Client(
    callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
    client_id=CLIENT_ID,
    protocol=mqtt.MQTTv5,
)
client.on_connect = on_connect
client.on_publish = on_publish
client.username_pw_set(MQTT_USER, MQTT_PASS)
client.tls_set(ca_certs=CA_FILE)

client.connect(BROKER, PORT, keepalive=30)
client.loop_start()
time.sleep(2)

payload = {
    "id": "node1-rbaca",
    "seq": 9999,
    "ts": int(time.time()),
    "co2_avg": 999.0,
    "co2_min": 999,
    "co2_max": 999,
    "t": 25.0,
    "rh": 50.0,
}
print(f"[TX] {MQTT_USER} coba publish ke {TARGET_TOPIC} (QoS 1)...")
client.publish(TARGET_TOPIC, json.dumps(payload), qos=1, retain=False)
time.sleep(3)

client.loop_stop()
client.disconnect()