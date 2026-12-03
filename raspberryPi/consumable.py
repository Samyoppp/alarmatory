class Consumable:
    def __init__(
        self,
        name,
        weightUsed,
        weightFull,
        alertThreshold,
        warningThreshold,
        calibrationFactor=26999.0,
        measureInterval=10
    ):
        self.name = name
        self.weightUsed = weightUsed
        self.weightFull = weightFull
        self.alertThreshold = alertThreshold
        self.warningThreshold = warningThreshold
        self.calibrationFactor = calibrationFactor
        self.measureInterval = int(measureInterval)  # Seconds between readings
        
        # Live state tracking for UI, usage delta calculation, & active alerts
        self.currentWeight = weightFull
        self.lastKnownWeight = None
        self.status = "OK"
        self.lastAlertTime = None