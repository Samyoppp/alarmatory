import json
import os
from datetime import datetime
from consumable import Consumable

BASE_DIR = os.path.dirname(__file__)
CONFIG_FILE = os.path.join(BASE_DIR, "config.json")
USAGE_FILE = os.path.join(BASE_DIR, "usage_history.json")

DEFAULT_SPECS = {
    "zipties": {
        "weightUsed": 0.0,
        "weightFull": 6.0,
        "alertThreshold": 0.2,
        "warningThreshold": 0.3,
        "calibrationFactor": 26999.0,
        "measureInterval": 10
    },
    "gluesticks": {
        "weightUsed": 0.0,
        "weightFull": 6.0,
        "alertThreshold": 0.2,
        "warningThreshold": 0.3,
        "calibrationFactor": 26999.0,
        "measureInterval": 10
    }
}

consumables = {}

def load_consumables():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r") as f:
                specs = json.load(f)
        except Exception as e:
            print(f"Error reading {CONFIG_FILE}: {e}")
            specs = DEFAULT_SPECS.copy()
    else:
        specs = DEFAULT_SPECS.copy()

    # Remove any bins that were deleted in config.json
    for existing_name in list(consumables.keys()):
        if existing_name not in specs:
            del consumables[existing_name]

    # Add or update existing bins in-place
    for name, s in specs.items():
        cal_factor = float(s.get("calibrationFactor", 26999.0))
        measure_sec = max(1, int(s.get("measureInterval", 10)))
        if name in consumables:
            item = consumables[name]
            item.weightUsed = float(s["weightUsed"])
            item.weightFull = float(s["weightFull"])
            item.alertThreshold = float(s["alertThreshold"])
            item.warningThreshold = float(s["warningThreshold"])
            item.calibrationFactor = cal_factor
            item.measureInterval = measure_sec
        else:
            consumables[name] = Consumable(
                name,
                float(s["weightUsed"]),
                float(s["weightFull"]),
                float(s["alertThreshold"]),
                float(s["warningThreshold"]),
                cal_factor,
                measure_sec
            )

def save_consumables_config():
    """Persists current consumable parameters (including updated weightUsed & measureInterval) to config.json."""
    out = {}
    for name, item in consumables.items():
        out[name] = {
            "weightUsed": round(item.weightUsed, 3),
            "weightFull": item.weightFull,
            "alertThreshold": item.alertThreshold,
            "warningThreshold": item.warningThreshold,
            "calibrationFactor": item.calibrationFactor,
            "measureInterval": int(item.measureInterval)
        }
    try:
        with open(CONFIG_FILE, "w") as f:
            json.dump(out, f, indent=2)
    except Exception as e:
        print(f"Error saving {CONFIG_FILE}: {e}")

def load_usage_history():
    if os.path.exists(USAGE_FILE):
        try:
            with open(USAGE_FILE, "r") as f:
                return json.load(f)
        except Exception as e:
            print(f"Error reading {USAGE_FILE}: {e}")
    return {}

def record_usage(consumable_name, delta_kg):
    """Logs consumed weight (kg) under YYYY-MM for yearly graphing."""
    if delta_kg <= 0:
        return
    history = load_usage_history()
    ym_key = datetime.now().strftime("%Y-%m")
    
    if consumable_name not in history:
        history[consumable_name] = {}
    
    history[consumable_name][ym_key] = round(history[consumable_name].get(ym_key, 0.0) + delta_kg, 3)
    
    try:
        with open(USAGE_FILE, "w") as f:
            json.dump(history, f, indent=2)
    except Exception as e:
        print(f"Error writing {USAGE_FILE}: {e}")

def get_yearly_monthly_totals(consumable_name, year=None):
    """Returns a 12-element list [Jan..Dec] of kg used for the given year."""
    if year is None:
        year = datetime.now().year
    history = load_usage_history()
    bin_hist = history.get(consumable_name, {})
    monthly = []
    for m in range(1, 13):
        key = f"{year}-{m:02d}"
        monthly.append(float(bin_hist.get(key, 0.0)))
    return monthly

load_consumables()

def isAlert(consumableName, weight):
    if consumableName not in consumables:
        print(f"Warning: {consumableName} not found in inventory registry.")
        return False
    
    consumable = consumables[consumableName]
    return weight < (consumable.alertThreshold * consumable.weightFull)

def isWarning(consumableName, weight):
    if consumableName not in consumables:
        print(f"Warning: {consumableName} not found in inventory registry.")
        return False
    
    consumable = consumables[consumableName]
    return weight < (consumable.warningThreshold * consumable.weightFull)