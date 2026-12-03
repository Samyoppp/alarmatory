#include <WiFi.h>
#include <PubSubClient.h>
#include <HX711.h>
#include <Preferences.h>

// Raspberry Pi Hotspot Credentials
const char* ssid = "Alarmatory_Pi_Net";
const char* password = "OEDKalarm6767";

// The Raspberry Pi AP Gateway IP Address
const char* mqtt_server = "192.168.4.1";
const int mqtt_port = 1883;

// HX711 Load Cell Pin Configuration
const int DT_PIN = 5;
const int SCK_PIN = 6;

HX711 scale;
Preferences preferences;
float calibration_factor = 26999.0; // Default, overridden by flash/MQTT

// Status LED Pins
const int redPin = 2;
const int yellowPin = 3;
const int greenPin = 4;

// Change per board/bin (e.g., "zipties", "gluesticks")
const char* consumableName = "zipties"; 

String statusTopic;
String calTopic;

WiFiClient espClient;
PubSubClient client(espClient);

void setLEDStatus(int red, int yellow, int green) {
  digitalWrite(redPin, red);
  digitalWrite(yellowPin, yellow);
  digitalWrite(greenPin, green);
}

void setup_wifi() {
  delay(10);
  Serial.begin(115200);
  Serial.println();
  Serial.print("Connecting to ");
  Serial.println(ssid);

  WiFi.mode(WIFI_STA);
  WiFi.begin(ssid, password);

  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }

  Serial.println("");
  Serial.println("WiFi connected!");
  Serial.print("ESP32-C3 IP address: ");
  Serial.println(WiFi.localIP());
}

void callback(char* topic, byte* payload, unsigned int length) {
  String msg = "";
  for (unsigned int i = 0; i < length; i++) {
    msg += (char)payload[i];
  }
  String topicStr = String(topic);

  Serial.print("MQTT received [");
  Serial.print(topicStr);
  Serial.print("]: ");
  Serial.println(msg);

  // 1. Handle Calibration Factor updates from Pi Technical Menu
  if (topicStr == calTopic) {
    float newFactor = msg.toFloat();
    if (newFactor > 0.0 && newFactor != calibration_factor) {
      calibration_factor = newFactor;
      scale.set_scale(calibration_factor);

      // Persist to non-volatile flash so it survives reboots/deep sleep
      preferences.begin("alarmatory", false);
      preferences.putFloat("cal_factor", calibration_factor);
      preferences.end();

      Serial.print("Updated & saved calibration_factor: ");
      Serial.println(calibration_factor);
    }
    return;
  }

  // 2. Handle LED Status feedback from Pi
  if (topicStr == statusTopic) {
    if (msg == "1") {
      setLEDStatus(HIGH, LOW, LOW);
    } else if (msg == "2") {
      setLEDStatus(LOW, HIGH, LOW);
    } else if (msg == "3") {
      setLEDStatus(LOW, LOW, HIGH);
    }
  }
}

void reconnect() {
  while (!client.connected()) {
    Serial.print("Attempting MQTT connection...");
    
    String clientId = "ESP32C3_" + String(consumableName) + "_" + String((uint32_t)ESP.getEfuseMac(), HEX);
    
    if (client.connect(clientId.c_str())) {
      Serial.println("connected to Mosquitto!");
      client.subscribe(statusTopic.c_str());
      client.subscribe(calTopic.c_str());
    } else {
      Serial.print("failed, rc=");
      Serial.print(client.state());
      Serial.println(" trying again in 5 seconds");
      delay(5000);
    }
  }
}

void setup() {
  pinMode(redPin, OUTPUT);
  pinMode(yellowPin, OUTPUT);
  pinMode(greenPin, OUTPUT);
  pinMode(9, INPUT_PULLUP); 

  setLEDStatus(LOW, LOW, LOW);

  statusTopic = "alarmatory/status/" + String(consumableName);
  calTopic = "alarmatory/cal/" + String(consumableName);

  // Load saved calibration factor from NVS flash
  preferences.begin("alarmatory", true);
  calibration_factor = preferences.getFloat("cal_factor", 26999.0);
  preferences.end();

  setup_wifi();
  
  Serial.print("Loaded calibration_factor: ");
  Serial.println(calibration_factor);

  // Initialize scale hardware
  scale.begin(DT_PIN, SCK_PIN);
  scale.set_scale(calibration_factor);
  scale.tare();

  client.setServer(mqtt_server, mqtt_port);
  client.setCallback(callback);
}

void loop() {
  if (!client.connected()) {
    reconnect();
  }
  client.loop();

  static unsigned long lastMsg = 0;
  if ((millis() - lastMsg > 1000)) {
    lastMsg = millis();

    float weightNow = scale.get_units(3);
    if (weightNow < 0) weightNow = 0.0;

    String jsonPayload = "{\"name\": \"" + String(consumableName) + "\", \"weight\": " + String(weightNow, 2) + "}";
    client.publish("alarmatory/sensors", jsonPayload.c_str());

    Serial.print("Published JSON to alarmatory/sensors: ");
    Serial.println(jsonPayload);
  }
}
