"""Turns hand landmarks into a comparable pose vector and recognises registered gestures."""
import numpy as np

WRIST = 0
MIDDLE_MCP = 9
INDEX_TIP = 8


def extract(points, width, height):
    """points: 21 (x, y[, z]) landmarks normalised 0..1.

    Returns (feature_vector, palm_ratio) or None.
    The vector is translation- and scale-invariant (relative to the wrist, divided by
    the wrist->middle-knuckle length); palm_ratio is the palm length / frame height and
    is used to estimate how far the hand is from the camera.
    """
    pts = np.asarray(points, dtype=np.float32)[:, :2] * np.array([width, height], dtype=np.float32)
    scale = float(np.linalg.norm(pts[MIDDLE_MCP] - pts[WRIST]))
    if scale < 1e-3:
        return None
    rel = (pts - pts[WRIST]) / scale
    return rel.reshape(-1), scale / float(height)


class GestureClassifier:
    """Nearest-neighbour matcher over the recorded samples of every gesture."""

    def __init__(self, gestures=()):
        rows, owners = [], []
        for g in gestures:
            for s in g.get("samples", []):
                if len(s) == 42:
                    rows.append(s)
                    owners.append(g["id"])
        self.X = np.asarray(rows, dtype=np.float32).reshape(-1, 42)
        self.owners = np.asarray(owners)

    def predict(self, feat, tolerance, k=5):
        """Returns (gesture_id or None, distance of the closest sample)."""
        if len(self.X) == 0:
            return None, float("inf")
        d = np.linalg.norm(self.X - feat, axis=1)
        idx = np.argsort(d)[:k]
        best = float(d[idx[0]])
        scores = {}
        for i in idx:
            if d[i] <= tolerance:
                gid = str(self.owners[i])
                scores[gid] = scores.get(gid, 0.0) + 1.0 / (float(d[i]) + 0.05)
        if not scores:
            return None, best
        return max(scores, key=scores.get), best

    def nearest_other(self, samples, exclude_id):
        """How close are these samples to the gestures that are already registered?

        Returns (gesture_id, median nearest-sample distance) for the most similar one.
        """
        mask = self.owners != exclude_id
        if not mask.any():
            return None, float("inf")
        S = np.asarray(samples, dtype=np.float32).reshape(-1, 42)
        best_id, best_val = None, float("inf")
        for gid in set(self.owners[mask].tolist()):
            G = self.X[self.owners == gid]
            dists = np.linalg.norm(S[:, None, :] - G[None, :, :], axis=2).min(axis=1)
            med = float(np.median(dists))
            if med < best_val:
                best_id, best_val = gid, med
        return best_id, best_val


class StabilityFilter:
    """Debounces raw per-frame matches into begin/end events."""

    def __init__(self):
        self.active = None
        self._cand = None
        self._cand_n = 0
        self._miss = 0

    def reset(self):
        self.active = None
        self._cand = None
        self._cand_n = 0
        self._miss = 0

    def update(self, raw, stable, release):
        events = []
        if raw is not None and raw != self.active:
            if raw == self._cand:
                self._cand_n += 1
            else:
                self._cand, self._cand_n = raw, 1
        else:
            self._cand, self._cand_n = None, 0

        if raw is not None and raw == self.active:
            self._miss = 0
        elif self.active is not None:
            self._miss += 1

        if self._cand is not None and self._cand_n >= stable:
            if self.active is not None:
                events.append(("end", self.active))
            self.active = self._cand
            events.append(("begin", self.active))
            self._cand, self._cand_n, self._miss = None, 0, 0
        elif self.active is not None and self._miss >= release:
            events.append(("end", self.active))
            self.active = None
            self._miss = 0
        return events
