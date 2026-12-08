import os
import json
import time
from datetime import datetime
import requests
import paho.mqtt.client as mqtt
from data import (
    consumables,
    isAlert,
    isWarning,
    load_consumables,
    save_consumables_config,
    record_usage
)

# Load variables from .env if present
env_path = os.path.join(os.path.dirname(__file__), ".env")
if os.path.exists(env_path):
    with open(env_path, "r") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, val = line.split("=", 1)
                os.environ[key.strip()] = val.strip().strip('"').strip("'")

# Configuration
SLACK_BOT_TOKEN = os.environ.get("SLACK_BOT_TOKEN", "")
SLACK_CHANNEL = "#alert-check"
MQTT_BROKER = "192.168.4.1"
MQTT_PORT = 1883
MQTT_TOPIC = "alarmatory/#"

def send_slack_notification(message):
    url = "https://slack.com/api/chat.postMessage"
    headers = {
        "Authorization": f"Bearer {SLACK_BOT_TOKEN}",
        "Content-Type": "application/json; charset=utf-8"
    }
    payload = {
        "channel": SLACK_CHANNEL,
        "text": f"🚨 *Alarmatory Alert:* {message}"
    }
    try:
        response = requests.post(url, headers=headers, json=payload, timeout=5)
        res_data = response.json()
        if res_data.get("ok"):
            print("Successfully sent message to Slack via Bot Token.")
        else:
            print(f"Failed to send to Slack API: {res_data.get('error')}")
    except Exception as e:
        print(f"Error sending to Slack: {e}")

def publish_all_ui_states(client):
    ui_state = {}
    for name, item in consumables.items():
        ui_state[name] = {
            "weight": round(item.currentWeight, 2),
            "weightUsed": round(item.weightUsed, 2),
            "measureInterval": item.measureInterval,
            "status": item.status,
            "lastAlertTime": item.lastAlertTime
        }
    client.publish("alarmatory/ui", payload=json.dumps(ui_state), qos=1, retain=True)

def publish_all_bin_settings(client):
    for name, item in consumables.items():
        client.publish(f"alarmatory/cal/{name}", payload=str(item.calibrationFactor), qos=1, retain=True)
        client.publish(f"alarmatory/freq/{name}", payload=str(item.measureInterval), qos=1, retain=True)

def on_connect(client, userdata, flags, rc):
    print(f"Connected to Mosquitto with result code {rc}")
    client.subscribe(MQTT_TOPIC)
    publish_all_bin_settings(client)
    publish_all_ui_states(client)

def on_message(client, userdata, msg):
    if msg.topic.startswith("alarmatory/tare/"):
        bin_name = msg.topic.split("/", 2)[2]
        if bin_name in consumables:
            consumables[bin_name].lastKnownWeight = None
            print(f"Tare command received for [{bin_name}] — reset usage baseline.")
        return

    if (
        msg.topic.startswith("alarmatory/status/")
        or msg.topic.startswith("alarmatory/cal/")
        or msg.topic.startswith("alarmatory/freq/")
        or msg.topic == "alarmatory/ui"
    ):
        return

    if msg.topic == "alarmatory/config":
        print("Reloading updated calibration & frequency parameters from config.json...")
        load_consumables()
        publish_all_bin_settings(client)
        publish_all_ui_states(client)
        return

    payload_str = msg.payload.decode("utf-8")
    print(f"Received MQTT [{msg.topic}]: {payload_str}")

    try:
        data = json.loads(payload_str)
        consumable_name = data.get("name")
        weight = float(data.get("weight", 0))

        if not consumable_name or consumable_name not in consumables:
            return

        item = consumables[consumable_name]

        # Track volume/weight used since the previous reading
        if item.lastKnownWeight is None:
            item.lastKnownWeight = weight
        else:
            diff = item.lastKnownWeight - weight
            if diff > 0.01:
                # Items were removed/used
                item.weightUsed = round(item.weightUsed + diff, 3)
                record_usage(consumable_name, diff)
                save_consumables_config()
                item.lastKnownWeight = weight
            elif weight > item.lastKnownWeight + 0.25:
                # Bin was refilled; update baseline without logging negative usage
                item.lastKnownWeight = weight

        item.currentWeight = weight
        previous_status = item.status

        if isAlert(consumable_name, weight):
            status_code = "1"
            new_status = "EMPTY"
        elif isWarning(consumable_name, weight):
            status_code = "2"
            new_status = "LOW"
        else:
            status_code = "3"
            new_status = "OK"

        if new_status in ("EMPTY", "LOW"):
            if item.lastAlertTime is None:
                item.lastAlertTime = datetime.now().strftime("%b %d, %I:%M %p")
            
            if previous_status != new_status:
                alert_desc = "empty" if new_status == "EMPTY" else "running low"
                send_slack_notification(f"[{msg.topic}] {consumable_name} {alert_desc}! Weight: {weight} kg")
        else:
            item.lastAlertTime = None

        item.status = new_status

        reply_topic = f"alarmatory/status/{consumable_name}"
        client.publish(reply_topic, payload=status_code, qos=1, retain=True)
        print(f"Sent status update [{reply_topic}]: {status_code}")

        publish_all_ui_states(client)

    except json.JSONDecodeError:
        print(f"Error: Payload on {msg.topic} was not valid JSON.")
    except Exception as e:
        print(f"Error processing message: {e}")

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1)
client.on_connect = on_connect
client.on_message = on_message

while True:
    try:
        client.connect(MQTT_BROKER, MQTT_PORT, 60)
        client.loop_forever()
    except Exception as e:
        print(f"MQTT connection failed ({e}), retrying in 3s...")
        time.sleep(3)