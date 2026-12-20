"""Camera + MediaPipe hand tracking + gesture dispatch, running on a background thread."""
import sys
import threading
import time


from actions import ActionRunner, action_kind, repeat_interval
from features import GestureClassifier, StabilityFilter, extract, INDEX_TIP

IS_WIN = sys.platform == "win32"


def open_camera(index, cv2, fast=False):
    backends = [cv2.CAP_DSHOW] if (IS_WIN and fast) else (
        [cv2.CAP_DSHOW, cv2.CAP_MSMF, cv2.CAP_ANY] if IS_WIN else [cv2.CAP_ANY]
    )
    for backend in backends:
        cap = cv2.VideoCapture(index, backend)
        if cap.isOpened():
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            ok, _ = cap.read()
            if ok:
                return cap
        cap.release()
    return None


def list_cameras(max_index=5):
    import cv2

    found = []
    for i in range(max_index):
        cap = open_camera(i, cv2, fast=True)
        if cap is not None:
            found.append(i)
            cap.release()
    return found


class Tracker:
    def __init__(self, cfg):
        self.cfg = cfg
        self.classifier = GestureClassifier()
        self.runner = ActionRunner(cfg, log=self._log)
        self.actions_enabled = True
        self.want_frame = True

        self._names = {}
        self._thread = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._suspend = 0
        self._toggle_req = threading.Event()
        self._cap = None
        self._frame = None
        self._frame_id = 0
        self.status = {
            "running": False, "error": None, "hand": False, "note": "",
            "raw": None, "active": None, "dist": None, "fps": 0.0,
            "last_action": "",
        }

    # ------------------------------------------------------------ public API
    def reload(self):
        """Rebuild the classifier after gestures were added / edited / removed."""
        gestures = self.cfg.gestures
        self._names = {g["id"]: g["name"] for g in gestures}
        self.classifier = GestureClassifier(gestures)

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        if self.running:
            return
        self._stop.clear()
        self.status = dict(self.status, running=True, error=None)
        self._thread = threading.Thread(target=self._run, name="tracker", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=4)
        self._thread = None
        with self._lock:
            self._frame = None
        self.status = dict(self.status, running=False, hand=False, raw=None, active=None, note="")

    def restart(self):
        self.stop()
        self.start()

    def suspend(self, delta):
        """Dialogs call suspend(+1) while open so no action fires during setup."""
        with self._lock:
            self._suspend = max(0, self._suspend + delta)

    def request_toggle_actions(self):
        self._toggle_req.set()

    def get_frame(self):
        with self._lock:
            return self._frame_id, self._frame

    # --- sample capture (setup / gesture registration) ---
    def begin_capture(self, n, timeout=10.0):
        with self._lock:
            self._cap = {"n": n, "buf": [], "deadline": time.time() + timeout, "state": "running"}

    def cancel_capture(self):
        with self._lock:
            self._cap = None

    def capture_state(self):
        """(state, count, samples). state: idle | running | done | timeout."""
        with self._lock:
            c = self._cap
            if c is None:
                return "idle", 0, []
            if c["state"] == "running":
                return "running", len(c["buf"]), None
            return c["state"], len(c["buf"]), list(c["buf"])

    # ------------------------------------------------------------ internals
    def _log(self, msg):
        self.status["last_action"] = msg

    def _set_error(self, msg):
        self.status = dict(self.status, running=False, error=msg)

    def _toggle_actions(self, holds):
        self.actions_enabled = not self.actions_enabled
        if not self.actions_enabled:
            self.runner.release_all()
            holds.clear()
        self._log("Gesture control " + ("RESUMED" if self.actions_enabled else "PAUSED"))

    @staticmethod
    def _pick_hand(res, want):
        if not res.multi_hand_landmarks:
            return None, None
        best = None
        for lm, hd in zip(res.multi_hand_landmarks, res.multi_handedness):
            c = hd.classification[0]
            if want != "Any" and c.label != want:
                continue
            if best is None or c.score > best[1]:
                best = (lm, c.score)
        return (best[0], best[1]) if best else (None, None)

    def _run(self):
        try:
            import cv2
            import mediapipe as mp
        except Exception as exc:  # pragma: no cover
            self._set_error(f"Could not load the vision libraries: {exc}")
            return

        index = int(self.cfg.data["camera_index"])
        cap = open_camera(index, cv2)
        if cap is None:
            self._set_error(f"Cannot open camera {index}. Is another app using it?")
            return

        mp_hands = mp.solutions.hands
        hands = mp_hands.Hands(
            static_image_mode=False,
            max_num_hands=2,
            model_complexity=int(self.cfg.data["settings"]["model_complexity"]),
            min_detection_confidence=0.6,
            min_tracking_confidence=0.5,
        )
        connections = list(mp_hands.HAND_CONNECTIONS)
        sm = StabilityFilter()
        holds = {}  # gesture id -> hold action id
        next_repeat = {}
        last_fired = {}
        fails = 0
        frames, t_fps = 0, time.time()
        fps = 0.0
        was_suspended = False

        try:
            while not self._stop.is_set():
                ok, frame = cap.read()
                if not ok:
                    fails += 1
                    if fails > 40:
                        self._set_error("The camera stopped sending images.")
                        break
                    time.sleep(0.03)
                    continue
                fails = 0

                frame = cv2.flip(frame, 1)  # mirror view: moving right moves right on screen
                h, w = frame.shape[:2]
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                rgb.flags.writeable = False
                res = hands.process(rgb)
                rgb.flags.writeable = True

                s = self.cfg.data["settings"]
                cal = self.cfg.data["calibration"]
                want_hand = self.cfg.data["hand"]
                lm, _score = self._pick_hand(res, want_hand)

                feat = tip = ratio = None
                if lm is not None:
                    pts = [(p.x, p.y) for p in lm.landmark]
                    out = extract(pts, w, h)
                    if out is not None:
                        feat, ratio = out
                        tip = pts[INDEX_TIP]

                if self._toggle_req.is_set():
                    self._toggle_req.clear()
                    self._toggle_actions(holds)

                with self._lock:
                    cap_req = self._cap
                    capturing = cap_req is not None and cap_req["state"] == "running"
                    suspended = self._suspend > 0
                    if capturing:
                        if feat is not None:
                            cap_req["buf"].append(
                                {"feat": feat.copy(), "tip": tip, "ratio": float(ratio)}
                            )
                        if len(cap_req["buf"]) >= cap_req["n"]:
                            cap_req["state"] = "done"
                        elif time.time() > cap_req["deadline"]:
                            cap_req["state"] = "timeout"

                # ---- recognise
                raw, dist, note = None, None, ""
                if feat is not None and not capturing:
                    gate_ok = True
                    pr = cal.get("palm_ratio")
                    if s["distance_gate"] and pr:
                        rel = ratio / pr
                        if rel < 0.45:
                            gate_ok, note = False, "Hand too far from the camera"
                        elif rel > 2.2:
                            gate_ok, note = False, "Hand too close to the camera"
                    if gate_ok:
                        raw, dist = self.classifier.predict(feat, float(s["tolerance"]))
                        if raw is None and self.classifier.X.shape[0]:
                            note = "Pose not recognised"

                # ---- debounce + dispatch
                if capturing or suspended:
                    if not was_suspended:
                        self.runner.release_all()
                        holds.clear()
                    sm.reset()
                    was_suspended = True
                else:
                    was_suspended = False
                    events = sm.update(raw, int(s["stable_frames"]), int(s["release_frames"]))
                    self._dispatch(events, sm.active, tip, holds, next_repeat, last_fired,
                                   float(s["cooldown"]))

                # ---- preview
                frames += 1
                now = time.time()
                if now - t_fps >= 1.0:
                    fps = frames / (now - t_fps)
                    frames, t_fps = 0, now
                self.status = dict(
                    self.status,
                    running=True, error=None, hand=lm is not None, note=note,
                    raw=raw, active=sm.active, dist=dist, fps=fps,
                )
                if self.want_frame:
                    self._draw(cv2, rgb, res, lm, connections, tip, sm.active, holds)
                    with self._lock:
                        self._frame = rgb
                        self._frame_id += 1
        except Exception as exc:  # pragma: no cover
            self._set_error(f"Tracking stopped: {exc}")
        finally:
            try:
                self.runner.release_all()
            except Exception:
                pass
            hands.close()
            cap.release()
            self.status = dict(self.status, running=False)

    def _dispatch(self, events, active, tip, holds, next_repeat, last_fired, cooldown):
        now = time.time()
        by_id = {g["id"]: g for g in self.cfg.gestures}
        for kind, gid in events:
            g = by_id.get(gid)
            if g is None:
                continue
            act, param = g["action"], g.get("param", "")
            k = action_kind(act)
            if kind == "begin":
                if act == "toggle_pause":
                    if now - last_fired.get(gid, 0) >= max(cooldown, 1.0):
                        last_fired[gid] = now
                        self._toggle_actions(holds)
                    continue
                if not self.actions_enabled:
                    continue
                if k == "hold":
                    self.runner.begin(act, param, tip)
                    holds[gid] = act
                    self._log(f"{g['name']}: {act} started")
                elif now - last_fired.get(gid, 0) >= cooldown or k == "repeat":
                    last_fired[gid] = now
                    self.runner.fire(act, param)
                    self._log(f"{g['name']}: {act}")
                    if k == "repeat":
                        next_repeat[gid] = now + repeat_interval(act)
            elif kind == "end":
                if gid in holds:
                    self.runner.end(holds.pop(gid))
                next_repeat.pop(gid, None)

        if not self.actions_enabled or active is None:
            return
        g = by_id.get(active)
        if g is None:
            return
        act, param = g["action"], g.get("param", "")
        k = action_kind(act)
        if k == "hold" and active in holds:
            self.runner.tick(act, param, tip)
        elif k == "repeat" and now >= next_repeat.get(active, now + 1):
            self.runner.fire(act, param)
            next_repeat[active] = now + repeat_interval(act)

    def _draw(self, cv2, rgb, res, picked, connections, tip, active, holds):
        h, w = rgb.shape[:2]
        x0, y0, x1, y1 = self.cfg.data["calibration"]["cursor_rect"]
        cv2.rectangle(rgb, (int(x0 * w), int(y0 * h)), (int(x1 * w), int(y1 * h)), (255, 200, 0), 1)
        if not res.multi_hand_landmarks:
            return
        for lm in res.multi_hand_landmarks:
            mine = lm is picked
            line = (255, 255, 255) if mine else (120, 120, 120)
            dot = (0, 230, 120) if mine else (150, 150, 150)
            pts = [(int(p.x * w), int(p.y * h)) for p in lm.landmark]
            for a, b in connections:
                cv2.line(rgb, pts[a], pts[b], line, 2)
            for p in pts:
                cv2.circle(rgb, p, 4, dot, -1)
            if mine and active is not None and active in holds:
                cv2.circle(rgb, pts[INDEX_TIP], 10, (255, 60, 60), 2)
