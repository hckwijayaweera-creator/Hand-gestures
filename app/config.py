"""Persistent configuration, stored as JSON in %APPDATA%\\HandGestureControl."""
import copy
import json
import os
import sys
import uuid

APP_NAME = "HandGestureControl"

DEFAULTS = {
    "version": 1,
    "setup_done": False,
    "camera_index": 0,
    "hand": "Right",  # Right | Left | Any
    "calibration": {
        "palm_ratio": None,  # palm length / frame height, measured during setup
        "cursor_rect": [0.2, 0.2, 0.8, 0.8],  # x0, y0, x1, y1 in the (mirrored) camera frame
    },
    "settings": {
        "smoothing": 0.6,  # cursor smoothing, 0 = raw, 0.9 = very smooth
        "tolerance": 0.85,  # max pose distance that still counts as a match
        "stable_frames": 6,  # frames a pose must be held before it triggers
        "release_frames": 5,  # frames of "not that pose" before it is released
        "cooldown": 1.0,  # seconds before the same one-shot gesture can fire again
        "model_complexity": 1,  # 0 = fast, 1 = accurate
        "distance_gate": True,  # ignore hands much farther/closer than calibrated
        "actions_on_start": True,
    },
    "gestures": [],
}


def config_dir():
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    path = os.path.join(base, APP_NAME)
    os.makedirs(path, exist_ok=True)
    return path


def resource_path(relative):
    """Path to a bundled data file (works from source and from the PyInstaller build)."""
    base = getattr(sys, "_MEIPASS", None)
    if base is None:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative)


def _merge(defaults, data):
    out = copy.deepcopy(defaults)
    for key, value in data.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key].update(value)
        else:
            out[key] = value
    return out


class Config:
    def __init__(self, path=None, data=None):
        self.path = path or os.path.join(config_dir(), "config.json")
        self.data = data if data is not None else copy.deepcopy(DEFAULTS)

    @classmethod
    def load(cls, path=None):
        cfg = cls(path)
        try:
            with open(cfg.path, "r", encoding="utf-8") as fh:
                cfg.data = _merge(DEFAULTS, json.load(fh))
        except (OSError, ValueError):
            pass
        return cfg

    def save(self):
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.data, fh, indent=1)
            os.replace(tmp, self.path)
        except OSError:
            pass

    # -- gestures ---------------------------------------------------------
    @property
    def gestures(self):
        return self.data["gestures"]

    def find(self, gesture_id):
        for g in self.gestures:
            if g["id"] == gesture_id:
                return g
        return None

    def add_gesture(self, name, action, param, samples):
        g = {
            "id": uuid.uuid4().hex[:10],
            "name": name,
            "action": action,
            "param": param,
            "samples": [[round(float(v), 4) for v in s] for s in samples],
        }
        self.gestures.append(g)
        return g

    def remove_gesture(self, gesture_id):
        self.data["gestures"] = [g for g in self.gestures if g["id"] != gesture_id]
