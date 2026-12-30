import json
import random
import time
import paho.mqtt.client as mqtt

BROKER = "nc2131c1.ala.asia-southeast1.emqxsl.com"
PORT = 8883
CA_FILE = "ca.crt"

NODE_ID = "node3-rlobi"
CLIENT_ID = "node3-rlobi-sim"
MQTT_USER = "node3-rlobi"
import os
from getpass import getpass
MQTT_PASS = os.environ.get('MQTT_PASS') or getpass('MQTT Password: ')

TOPIC_UDARA = "kampus/perpus/lt1/rlobi/udara"
TOPIC_STATUS = "kampus/perpus/lt1/rlobi/status"

def on_connect(client, userdata, connect_flags, reason_code, properties):
    print(f"[MQTT] Konek: {reason_code}")

client = mqtt.Client(
    callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
    client_id=CLIENT_ID,
)
client.on_connect = on_connect
client.username_pw_set(MQTT_USER, MQTT_PASS)
client.tls_set(ca_certs=CA_FILE)
client.will_set(TOPIC_STATUS, "offline", qos=1, retain=True)

client.connect(BROKER, PORT, keepalive=30)
client.loop_start()
time.sleep(1)
client.publish(TOPIC_STATUS, "online", qos=1, retain=True)

seq = 1
try:
    while True:
        co2_avg = round(random.uniform(520.0, 620.0), 1)
        payload = {
            "id": NODE_ID,
            "seq": seq,
            "ts": int(time.time()),
            "co2_avg": co2_avg,
            "co2_min": int(co2_avg - 15),
            "co2_max": int(co2_avg + 15),
            "t": round(random.uniform(25.5, 26.5), 1),
            "rh": round(random.uniform(55.0, 60.0), 1),
        }
        client.publish(TOPIC_UDARA, json.dumps(payload), qos=0, retain=False)
        print(f"[TX] seq={seq} -> {payload}")
        seq += 1
        time.sleep(10)
except KeyboardInterrupt:
    print("\nDihentikan.")
finally:
    client.publish(TOPIC_STATUS, "offline", qos=1, retain=True)
    time.sleep(0.5)
    client.loop_stop()
    client.disconnect()