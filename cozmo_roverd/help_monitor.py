"""Sample-driven physical help detection; never issues hardware commands."""
import math


def vector(data):
    try:
        v = tuple(float(data[k]) for k in ("x", "y", "z"))
        return v if all(math.isfinite(x) for x in v) else None
    except (TypeError, KeyError, ValueError):
        return None


class HelpMonitor:
    MAX_GAP = 1.0
    RULES = {
        "side": (5, "Cozmo has tipped onto its side"),
        "inverted": (5, "Cozmo is upside down"),
        "tilted": (30, "Cozmo is stuck in an abnormal orientation"),
        "cliff": (600, "Cozmo's cliff sensor remains active"),
        "stall": (30, "Cozmo's drive wheels appear to be obstructed"),
    }

    def __init__(self):
        self.elapsed = {}
        self.recovery = {}
        self.active = set()
        self.previous = {}
        self.last = None
        self.gravity = None
        self.state = {"needed": False, "reason": ""}

    def pause(self):
        self.last = None
        self.previous.clear()
        self.gravity = None

    def observe(self, sample, wheels, now, *, docked=False):
        if docked:
            self.__init__()
            return self.state
        dt = 0 if self.last is None else now - self.last
        if not 0 < dt <= self.MAX_GAP:
            dt = 0
            self.previous.clear()
            self.gravity = None
        self.last = now
        a = vector(sample.get("accelerometer"))
        orientation = None
        if a and math.hypot(*a) > 1e-6 and not sample.get("falling"):
            norm = math.hypot(*a)
            unit = tuple(x / norm for x in a)
            alpha = 1 - math.exp(-dt / .25) if dt else 1
            self.gravity = unit if self.gravity is None else tuple(
                x + alpha * (y - x) for x, y in zip(self.gravity, unit))
            x, y, z = self.gravity
            if math.hypot(x, y, z) > .5:
                # Cozmo body axes: x forward, y lateral, z upward at rest.
                tilt = math.degrees(math.atan2(math.hypot(x, y), z))
                if tilt >= 145:
                    orientation = "inverted"
                elif abs(y) / math.hypot(x, y, z) >= math.sin(math.radians(70)):
                    orientation = "side"
                elif tilt >= 65:
                    orientation = "tilted"
                elif tilt <= 35:
                    orientation = "upright"
                else:
                    orientation = "ambiguous"
        speeds = sample.get("wheel_speeds_mmps") or {}
        comparisons = []
        for command, key in zip(wheels, ("left", "right")):
            if abs(command) >= 20:
                measured = speeds.get(key)
                comparisons.append(None if measured is None else abs(measured) <= 5)
        stalled = (True if True in comparisons else None if None in comparisons else False)
        if sample.get("picked_up") or sample.get("falling") or orientation in ("side", "inverted", "tilted"):
            stalled = False
        conditions = {
            k: None if orientation in (None, "ambiguous") else orientation == k
            for k in ("side", "inverted", "tilted")
        }
        conditions["cliff"] = sample.get("cliff_detected")
        conditions["stall"] = stalled
        for key, condition in conditions.items():
            if condition is None:
                self.previous.pop(key, None)
                continue
            increment = dt if self.previous.get(key) is condition else 0
            self.previous[key] = condition
            if condition:
                self.recovery[key] = 0
                self.elapsed[key] = self.elapsed.get(key, 0) + increment
                if self.elapsed[key] >= self.RULES[key][0]:
                    self.active.add(key)
            else:
                self.elapsed[key] = 0
                self.recovery[key] = self.recovery.get(key, 0) + increment
                if self.recovery[key] >= 2:
                    self.active.discard(key)
        reasons = [reason for key, (_, reason) in self.RULES.items() if key in self.active]
        self.state = {"needed": bool(reasons), "reason": "; ".join(reasons)}
        return self.state
