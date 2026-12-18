"""
SwaraChair core logic.

No camera, screen or audio needed here, so everything in this file can be
unit-tested (see test_core.py).
"""

import csv
import json
import math
import os
import time
from collections import Counter, deque

WIDTH, HEIGHT = 900, 600

DEFAULT_CONFIG = {
    "language": "ta",          # ta, en, hi, te, kn
    "mode": "gesture",         # gesture or keyboard
    "layout": "Home",          # Home, Hospital corridor, Open hall
    "move_speed": 3,           # pixels per frame
    "warn_distance": 90,       # simulated cm: warning starts
    "brake_distance": 40,      # simulated cm: auto-brake
    "smoothing_frames": 5,     # gesture stability (higher = steadier, slower)
    "camera_index": 0,
    "left_zone": 0.35,         # hand x < this  -> LEFT
    "right_zone": 0.65,        # hand x > this  -> RIGHT
    "forward_zone": 0.45,      # hand y < this  -> FORWARD
}

LANGUAGES = {
    "ta": "Tamil",
    "en": "English",
    "hi": "Hindi",
    "te": "Telugu",
    "kn": "Kannada",
}

# Voice phrases. Tamil is the primary language; please have a native speaker
# confirm the other languages before showing them to an external audience.
PHRASES = {
    "ta": {
        "forward": "முன்னோக்கி நகர்கிறேன்",
        "left": "இடது பக்கம் திரும்புகிறேன்",
        "right": "வலது பக்கம் திரும்புகிறேன்",
        "stop": "நிறுத்தம்",
        "warning": "எச்சரிக்கை, தடை அருகில் உள்ளது",
        "brake": "தடை மிக அருகில், தானாக நிறுத்துகிறேன்",
    },
    "en": {
        "forward": "Moving forward",
        "left": "Turning left",
        "right": "Turning right",
        "stop": "Stopped",
        "warning": "Warning, obstacle nearby",
        "brake": "Obstacle very close, stopping automatically",
    },
    "hi": {
        "forward": "आगे बढ़ रहा हूँ",
        "left": "बाईं ओर मुड़ रहा हूँ",
        "right": "दाईं ओर मुड़ रहा हूँ",
        "stop": "रुक गया",
        "warning": "चेतावनी, बाधा पास है",
        "brake": "बाधा बहुत पास है, अपने आप रुक रहा हूँ",
    },
    "te": {
        "forward": "ముందుకు వెళ్తున్నాను",
        "left": "ఎడమ వైపు తిరుగుతున్నాను",
        "right": "కుడి వైపు తిరుగుతున్నాను",
        "stop": "ఆగాను",
        "warning": "హెచ్చరిక, అడ్డంకి దగ్గరలో ఉంది",
        "brake": "అడ్డంకి చాలా దగ్గరగా ఉంది, ఆటోమేటిక్‌గా ఆగుతున్నాను",
    },
    "kn": {
        "forward": "ಮುಂದೆ ಹೋಗುತ್ತಿದ್ದೇನೆ",
        "left": "ಎಡಕ್ಕೆ ತಿರುಗುತ್ತಿದ್ದೇನೆ",
        "right": "ಬಲಕ್ಕೆ ತಿರುಗುತ್ತಿದ್ದೇನೆ",
        "stop": "ನಿಲ್ಲಿಸಿದೆ",
        "warning": "ಎಚ್ಚರಿಕೆ, ಅಡಚಣೆ ಹತ್ತಿರದಲ್ಲಿದೆ",
        "brake": "ಅಡಚಣೆ ತುಂಬಾ ಹತ್ತಿರ, ತಾನಾಗಿ ನಿಲ್ಲಿಸುತ್ತಿದ್ದೇನೆ",
    },
}

# Obstacle layouts: lists of (x, y, w, h)
LAYOUTS = {
    "Home": [
        (150, 150, 100, 30),
        (600, 250, 30, 150),
        (350, 80, 150, 25),
        (100, 400, 25, 120),
    ],
    "Hospital corridor": [
        (0, 250, 380, 25),     # wall left of the doorway
        (520, 250, 380, 25),   # wall right of the doorway
        (700, 420, 120, 25),   # bed
        (120, 420, 90, 25),    # cabinet
    ],
    "Open hall": [
        (200, 200, 60, 60),
        (640, 200, 60, 60),
        (420, 380, 60, 60),
    ],
}

START_POS = (WIDTH // 2, HEIGHT - 60)


# ---------------- config ----------------
def load_config(path):
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(path, encoding="utf-8") as f:
            user = json.load(f)
        for key, value in user.items():
            if key in cfg:
                cfg[key] = value
    except (OSError, ValueError):
        pass  # missing or broken file -> defaults
    if cfg["language"] not in LANGUAGES:
        cfg["language"] = "ta"
    if cfg["layout"] not in LAYOUTS:
        cfg["layout"] = "Home"
    if cfg["mode"] not in ("gesture", "keyboard"):
        cfg["mode"] = "gesture"
    return cfg


def save_config(path, cfg):
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except OSError:
        pass


# ---------------- geometry / safety ----------------
def nearest_obstacle(x, y, rects):
    """Return (distance, (px, py)) to the closest point of any obstacle."""
    best = (float("inf"), (x, y))
    for (ox, oy, ow, oh) in rects:
        px = min(max(x, ox), ox + ow)
        py = min(max(y, oy), oy + oh)
        d = math.hypot(x - px, y - py)
        if d < best[0]:
            best = (d, (px, py))
    return best


def safety_level(distance, warn, brake):
    if distance < brake:
        return "brake"
    if distance < warn:
        return "warning"
    return "safe"


def step(x, y, command, rects, speed, warn, brake):
    """
    Apply one movement command.
    Returns (new_x, new_y, level, blocked).
    Auto-brake: the chair will not move closer to an obstacle once it is
    inside the brake distance, but it can always move away.
    """
    dx, dy = {
        "forward": (0, -speed),
        "left": (-speed, 0),
        "right": (speed, 0),
    }.get(command, (0, 0))
    nx = max(20, min(WIDTH - 20, x + dx))
    ny = max(20, min(HEIGHT - 20, y + dy))

    # Check every obstacle on its own, so a very close obstacle on one side
    # can never hide an approach towards a different obstacle.
    blocked = False
    if dx or dy:
        for rect in rects:
            d_now, _ = nearest_obstacle(x, y, [rect])
            d_new, _ = nearest_obstacle(nx, ny, [rect])
            if d_new < brake and d_new < d_now:
                blocked = True
                break
    if blocked:
        nx, ny = x, y

    d_final, _ = nearest_obstacle(nx, ny, rects)
    # When auto-brake fires the chair is held just outside the brake distance,
    # so report BRAKE explicitly (red) instead of the distance-based level.
    level = "brake" if blocked else safety_level(d_final, warn, brake)
    return nx, ny, level, blocked


# ---------------- gesture smoothing ----------------
class GestureSmoother:
    """
    Majority vote over the last N frames so a shaky hand does not make the
    chair jitter. STOP is never delayed: one stop frame stops immediately
    (safety first).
    """

    def __init__(self, frames=5):
        self.buf = deque(maxlen=max(1, int(frames)))

    def update(self, command):
        if command == "stop":
            self.buf.clear()
            return "stop"
        self.buf.append(command)
        winner, count = Counter(self.buf).most_common(1)[0]
        # need a clear majority, otherwise stay safe
        return winner if count * 2 > len(self.buf) else "stop"


# ---------------- session logging ----------------
class SessionLogger:
    def __init__(self, language, layout, mode):
        self.start = time.time()
        self.language, self.layout, self.mode = language, layout, mode
        self.rows = []
        self.commands = Counter()
        self.warnings = 0
        self.brakes = 0
        self.min_distance = float("inf")
        self.distance_moved = 0.0
        self._prev_level = "safe"
        self._prev_blocked = False
        self._prev_cmd = None

    def record(self, command, level, blocked, dist, x, y, moved):
        self.commands[command] += 1
        self.distance_moved += moved
        if dist < self.min_distance:
            self.min_distance = dist
        if level == "warning" and self._prev_level == "safe":
            self.warnings += 1
            self._row("WARNING", command, level, dist, x, y)
        if blocked and not self._prev_blocked:
            self.brakes += 1
            self._row("AUTO_BRAKE", command, level, dist, x, y)
        if command != self._prev_cmd:
            self._row("COMMAND", command, level, dist, x, y)
        self._prev_level, self._prev_blocked, self._prev_cmd = level, blocked, command

    def _row(self, event, command, level, dist, x, y):
        self.rows.append({
            "time_s": round(time.time() - self.start, 2),
            "event": event,
            "command": command,
            "safety": level,
            "obstacle_cm": round(dist, 1) if dist != float("inf") else "",
            "x": int(x),
            "y": int(y),
        })

    def summary(self):
        duration = time.time() - self.start
        return {
            "duration_s": round(duration, 1),
            "language": LANGUAGES.get(self.language, self.language),
            "layout": self.layout,
            "mode": self.mode,
            "distance_moved_cm": int(self.distance_moved),
            "warnings": self.warnings,
            "auto_brakes": self.brakes,
            "closest_approach_cm": (round(self.min_distance, 1)
                                    if self.min_distance != float("inf") else "n/a"),
            "frames_by_command": dict(self.commands),
        }

    def save(self, folder):
        os.makedirs(folder, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        events_path = os.path.join(folder, f"session_{stamp}_events.csv")
        summary_path = os.path.join(folder, f"session_{stamp}_summary.txt")
        fields = ["time_s", "event", "command", "safety", "obstacle_cm", "x", "y"]
        with open(events_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            writer.writerows(self.rows)
        with open(summary_path, "w", encoding="utf-8") as f:
            f.write("SwaraChair session summary\n" + "=" * 28 + "\n")
            for key, value in self.summary().items():
                f.write(f"{key}: {value}\n")
        return events_path, summary_path
