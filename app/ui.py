"""Tkinter user interface: main window, first-run setup wizard, gesture registration."""
import queue
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import numpy as np
from PIL import Image, ImageTk

from actions import ACTIONS, ACTION_LABEL, LABEL_TO_ID, action_hint
from config import APP_NAME, Config, resource_path
from tracker import Tracker, list_cameras

FONT = ("Segoe UI", 10)
FONT_BOLD = ("Segoe UI", 10, "bold")
FONT_BIG = ("Segoe UI", 13, "bold")
IS_WIN = sys.platform == "win32"


# ---------------------------------------------------------------- helpers
class PreviewCanvas(tk.Canvas):
    """Shows the live camera image (already mirrored, with the hand skeleton drawn)."""

    def __init__(self, master, width, height):
        super().__init__(master, width=width, height=height, bg="#161616", highlightthickness=0)
        self.w, self.h = width, height
        self._photo = None
        self._item = None
        self._last_id = -1
        self._text = self.create_text(
            width // 2, height // 2, text="Camera is off", fill="#888", font=("Segoe UI", 12)
        )

    def show(self, frame_id, rgb):
        if rgb is None:
            if self._item is not None:
                self.delete(self._item)
                self._item = None
            self.itemconfigure(self._text, state="normal")
            self._last_id = -1
            return
        if frame_id == self._last_id:
            return
        self._last_id = frame_id
        img = Image.fromarray(rgb).resize((self.w, self.h), Image.Resampling.BILINEAR)
        self._photo = ImageTk.PhotoImage(img)
        if self._item is None:
            self._item = self.create_image(0, 0, anchor="nw", image=self._photo)
        else:
            self.itemconfigure(self._item, image=self._photo)
        self.itemconfigure(self._text, state="hidden")


def run_capture(widget, tracker, n, timeout, countdown, on_status, on_progress, on_done):
    """Countdown, then record n frames of the hand. on_done(ok, samples)."""
    state = {"cancel": False}

    def alive():
        return (not state["cancel"]) and widget.winfo_exists()

    def count(c):
        if not alive():
            return
        if c > 0:
            on_status(f"Get ready...  {c}")
            widget.after(1000, lambda: count(c - 1))
        else:
            on_status("Recording - hold the pose")
            tracker.begin_capture(n, timeout)
            poll()

    def poll():
        if not alive():
            tracker.cancel_capture()
            return
        st, cnt, samples = tracker.capture_state()
        if st == "running":
            on_progress(cnt / float(n))
            widget.after(50, poll)
        else:
            on_progress(min(1.0, cnt / float(n)))
            on_done(st == "done", samples or [])

    count(countdown)
    return state


def start_with_windows(enabled):
    """Adds / removes the app from the current user's Windows start-up list."""
    import winreg

    key = winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run",
        0, winreg.KEY_SET_VALUE,
    )
    try:
        if enabled:
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, f'"{sys.executable}" --minimized')
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
            except FileNotFoundError:
                pass
    finally:
        winreg.CloseKey(key)


class HotkeyListener(threading.Thread):
    """Global Ctrl+Alt+G = pause / resume gesture control (Windows only)."""

    def __init__(self, callback):
        super().__init__(daemon=True)
        self.callback = callback

    def run(self):
        if not IS_WIN:
            return
        try:
            import ctypes
            from ctypes import wintypes as wt

            u = ctypes.windll.user32
            MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x1, 0x2, 0x4000
            if not u.RegisterHotKey(None, 1, MOD_ALT | MOD_CONTROL | MOD_NOREPEAT, ord("G")):
                return
            msg = wt.MSG()
            while u.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
                if msg.message == 0x0312:  # WM_HOTKEY
                    self.callback()
        except Exception:
            pass


# ---------------------------------------------------------------- gesture dialog
class GestureDialog(tk.Toplevel):
    """Register a new gesture (or edit one): name, action, and record the hand pose."""

    N_SAMPLES = 60

    def __init__(self, app, gesture=None, on_saved=None):
        super().__init__(app)
        self.app = app
        self.gesture = gesture
        self.on_saved = on_saved
        self.samples = list(gesture["samples"]) if gesture else []
        self._capture = None
        self._released = False
        self.title("Edit gesture" if gesture else "Register a new gesture")
        self.transient(app)
        self.resizable(False, False)
        app.tracker.suspend(+1)
        self._icon()

        sc = app.ui_scale
        root = ttk.Frame(self, padding=12)
        root.pack(fill="both", expand=True)

        left = ttk.Frame(root)
        left.pack(side="left", anchor="n")
        self.preview = PreviewCanvas(left, int(400 * sc), int(300 * sc))
        self.preview.pack()
        app.register_preview(self.preview)
        self.progress = ttk.Progressbar(left, maximum=1.0, length=int(400 * sc))
        self.progress.pack(pady=(8, 2))
        self.lbl_status = ttk.Label(left, text="", font=FONT_BOLD)
        self.lbl_status.pack(anchor="w")

        right = ttk.Frame(root)
        right.pack(side="left", fill="both", padx=(14, 0))
        ttk.Label(right, text="1. Name", font=FONT_BOLD).pack(anchor="w")
        self.var_name = tk.StringVar(value=gesture["name"] if gesture else "")
        ttk.Entry(right, textvariable=self.var_name, width=36).pack(anchor="w", pady=(2, 10))

        ttk.Label(right, text="2. What should it do?", font=FONT_BOLD).pack(anchor="w")
        self.var_action = tk.StringVar(
            value=ACTION_LABEL[gesture["action"]] if gesture else ACTIONS[7][1]
        )
        self.cmb_action = ttk.Combobox(
            right, textvariable=self.var_action, state="readonly", width=44,
            values=[a[1] for a in ACTIONS],
        )
        self.cmb_action.pack(anchor="w", pady=(2, 4))
        self.cmb_action.bind("<<ComboboxSelected>>", lambda e: self._action_changed())
        self.var_param = tk.StringVar(value=gesture.get("param", "") if gesture else "")
        self.lbl_param = ttk.Label(right, text="", foreground="#555")
        self.lbl_param.pack(anchor="w")
        self.ent_param = ttk.Entry(right, textvariable=self.var_param, width=46)
        self.ent_param.pack(anchor="w", pady=(0, 10))

        ttk.Label(right, text="3. Show the gesture to the camera", font=FONT_BOLD).pack(anchor="w")
        ttk.Label(
            right, wraplength=int(330 * sc), foreground="#555", justify="left",
            text=("Make the hand pose, press Record, then hold it while tilting and moving your "
                  "hand slightly so the app learns small variations."),
        ).pack(anchor="w", pady=(2, 6))
        self.btn_rec = ttk.Button(right, text="Record gesture", command=self._record)
        self.btn_rec.pack(anchor="w")
        self.lbl_samples = ttk.Label(right, text="")
        self.lbl_samples.pack(anchor="w", pady=(6, 14))

        btns = ttk.Frame(right)
        btns.pack(anchor="e", side="bottom", fill="x")
        ttk.Button(btns, text="Cancel", command=self.destroy).pack(side="right")
        self.btn_save = ttk.Button(btns, text="Save gesture", command=self._save)
        self.btn_save.pack(side="right", padx=6)

        self._action_changed()
        self._update_samples_label()
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.after(80, self._grab)

    def _icon(self):
        try:
            self.iconbitmap(resource_path("assets/icon.ico"))
        except Exception:
            pass

    def _grab(self):
        try:
            self.grab_set()
        except tk.TclError:
            pass

    def destroy(self):
        if self._capture:
            self._capture["cancel"] = True
        if not self._released:
            self._released = True
            self.app.tracker.suspend(-1)
            self.app.unregister_preview(self.preview)
        super().destroy()

    def _action_changed(self):
        aid = LABEL_TO_ID[self.var_action.get()]
        hint = action_hint(aid)
        if hint:
            self.lbl_param.config(text=hint)
            self.ent_param.config(state="normal")
        else:
            self.lbl_param.config(text="")
            self.var_param.set("")
            self.ent_param.config(state="disabled")

    def _update_samples_label(self):
        if self.samples:
            self.lbl_samples.config(text=f"Recorded: {len(self.samples)} samples", foreground="#0a7a2f")
        else:
            self.lbl_samples.config(text="Nothing recorded yet", foreground="#a00")

    def _record(self):
        self.btn_rec.config(state="disabled")
        self.btn_save.config(state="disabled")
        if not self.app.tracker.running:
            self.app.tracker.start()
        self._capture = run_capture(
            self, self.app.tracker, self.N_SAMPLES, 12.0, 3,
            lambda t: self.lbl_status.config(text=t),
            lambda v: self.progress.config(value=v),
            self._recorded,
        )

    def _recorded(self, ok, samples):
        self.btn_rec.config(state="normal")
        self.btn_save.config(state="normal")
        if not ok or len(samples) < self.N_SAMPLES * 0.6:
            self.lbl_status.config(text="Hand not seen clearly - try again")
            messagebox.showwarning(
                "Gesture not recorded",
                "The camera could not see the configured hand clearly enough.\n\n"
                "Check the lighting, keep your whole hand in view and make sure you use the "
                f"hand chosen in setup ({self.app.cfg.data['hand']}).",
                parent=self,
            )
            return
        self.samples = [s["feat"].tolist() for s in samples]
        self.lbl_status.config(text="Recorded")
        self._update_samples_label()

    def _save(self):
        name = self.var_name.get().strip()
        action = LABEL_TO_ID[self.var_action.get()]
        param = self.var_param.get().strip()
        if not name:
            messagebox.showwarning("Name needed", "Please give the gesture a name.", parent=self)
            return
        if len(self.samples) < 20:
            messagebox.showwarning("Record it first", "Press 'Record gesture' first.", parent=self)
            return
        if action in ("custom_hotkey", "run_program") and not param:
            messagebox.showwarning("Missing detail", "This action needs the extra field filled in.", parent=self)
            return
        if action == "custom_hotkey":
            from actions import parse_hotkey

            if not parse_hotkey(param):
                messagebox.showwarning(
                    "Unknown shortcut",
                    "Could not understand that shortcut. Use names like ctrl+shift+s, alt+left, f5.",
                    parent=self,
                )
                return

        cfg, tracker = self.app.cfg, self.app.tracker
        gid = self.gesture["id"] if self.gesture else None
        other, dist = tracker.classifier.nearest_other(self.samples, gid)
        if other is not None and dist < 0.6:
            other_name = tracker._names.get(other, "another gesture")
            if not messagebox.askyesno(
                "Very similar pose",
                f"This pose looks almost identical to '{other_name}'. The app may confuse them.\n\n"
                "Save anyway?",
                parent=self,
            ):
                return

        if self.gesture:
            self.gesture.update(
                name=name, action=action, param=param,
                samples=[[round(float(v), 4) for v in s] for s in self.samples],
            )
        else:
            cfg.add_gesture(name, action, param, self.samples)
        cfg.save()
        tracker.reload()
        if self.on_saved:
            self.on_saved()
        self.destroy()


# ---------------------------------------------------------------- setup wizard
class SetupWizard(tk.Toplevel):
    TITLES = [
        "Step 1 of 4 - Camera and hand",
        "Step 2 of 4 - Hand calibration",
        "Step 3 of 4 - Cursor area",
        "Step 4 of 4 - Register gestures",
    ]

    def __init__(self, app, first_run):
        super().__init__(app)
        self.app = app
        self.first_run = first_run
        self.finished = False
        self.step = 0
        self._capture = None
        self._busy = False
        self._released = False
        self._corners = []
        self.title("Hand Gesture Control - Setup")
        self.transient(app)
        self.resizable(False, False)
        app.tracker.suspend(+1)
        try:
            self.iconbitmap(resource_path("assets/icon.ico"))
        except Exception:
            pass

        sc = app.ui_scale
        root = ttk.Frame(self, padding=12)
        root.pack(fill="both", expand=True)
        left = ttk.Frame(root)
        left.pack(side="left", anchor="n")
        self.preview = PreviewCanvas(left, int(480 * sc), int(360 * sc))
        self.preview.pack()
        app.register_preview(self.preview)
        self.progress = ttk.Progressbar(left, maximum=1.0, length=int(480 * sc))
        self.progress.pack(pady=(8, 2))
        self.lbl_status = ttk.Label(left, text="", font=FONT_BOLD, wraplength=int(480 * sc))
        self.lbl_status.pack(anchor="w")

        right = ttk.Frame(root, width=int(360 * sc))
        right.pack(side="left", fill="both", expand=True, padx=(14, 0))
        self.lbl_title = ttk.Label(right, font=FONT_BIG)
        self.lbl_title.pack(anchor="w")
        self.lbl_info = ttk.Label(right, wraplength=int(340 * sc), justify="left")
        self.lbl_info.pack(anchor="w", pady=(6, 10))
        self.body = ttk.Frame(right)
        self.body.pack(fill="both", expand=True, anchor="n")

        nav = ttk.Frame(right)
        nav.pack(side="bottom", fill="x", pady=(12, 0))
        self.btn_next = ttk.Button(nav, text="Next", command=self._next)
        self.btn_next.pack(side="right")
        self.btn_back = ttk.Button(nav, text="Back", command=self._back)
        self.btn_back.pack(side="right", padx=6)
        self.btn_skip = ttk.Button(nav, text="Skip", command=self._skip)

        self.var_cam = tk.StringVar()
        self.var_hand = tk.StringVar(value=app.cfg.data["hand"] if app.cfg.data["hand"] in ("Left", "Right") else "Right")
        self._cams = []

        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.after(80, self._grab)
        self._show_step()

    # -- plumbing
    def _grab(self):
        try:
            self.grab_set()
        except tk.TclError:
            pass

    def destroy(self):
        if self._capture:
            self._capture["cancel"] = True
        if not self._released:
            self._released = True
            self.app.tracker.suspend(-1)
            self.app.unregister_preview(self.preview)
        super().destroy()

    def _cancel(self):
        if self._busy:
            return
        if self.first_run and not self.finished:
            if not messagebox.askyesno(
                "Quit setup?", "Setup is not finished. Quit the application?", parent=self
            ):
                return
            self.app.quit_app()
            return
        self.destroy()

    def _clear_body(self):
        for w in self.body.winfo_children():
            w.destroy()
        self.progress.config(value=0)
        self.lbl_status.config(text="")
        self.btn_skip.pack_forget()

    def _set_busy(self, busy):
        self._busy = busy
        state = "disabled" if busy else "normal"
        self.btn_next.config(state=state)
        self.btn_back.config(state=state)

    def _show_step(self):
        self._clear_body()
        self.lbl_title.config(text=self.TITLES[self.step])
        self.btn_back.config(state="normal" if self.step > 0 else "disabled")
        self.btn_next.config(text="Finish" if self.step == 3 else "Next", state="normal")
        getattr(self, f"_step{self.step}")()

    def _back(self):
        if self.step > 0:
            self.step -= 1
            self._show_step()

    def _next(self):
        if self.step == 0 and not self._apply_step0():
            return
        if self.step == 1 and not self.app.cfg.data["calibration"]["palm_ratio"]:
            messagebox.showinfo("Calibrate first", "Please run the hand calibration first.", parent=self)
            return
        if self.step == 3:
            self._finish()
            return
        self.step += 1
        self._show_step()

    def _skip(self):
        if self.step == 2:
            self.step += 1
            self._show_step()

    # -- step 0: camera + hand
    def _step0(self):
        self.lbl_info.config(
            text="Choose the camera and the hand you will use to control the PC. "
                 "Only this hand is tracked, so your other hand can move freely."
        )
        ttk.Label(self.body, text="Camera", font=FONT_BOLD).pack(anchor="w")
        row = ttk.Frame(self.body)
        row.pack(anchor="w", pady=(2, 10))
        self.cmb_cam = ttk.Combobox(row, textvariable=self.var_cam, state="readonly", width=22)
        self.cmb_cam.pack(side="left")
        self.btn_scan = ttk.Button(row, text="Scan cameras", command=self._scan)
        self.btn_scan.pack(side="left", padx=6)
        self.cmb_cam.bind("<<ComboboxSelected>>", lambda e: self._camera_picked())

        ttk.Label(self.body, text="Hand", font=FONT_BOLD).pack(anchor="w")
        hr = ttk.Frame(self.body)
        hr.pack(anchor="w", pady=2)
        ttk.Radiobutton(hr, text="Right hand", value="Right", variable=self.var_hand).pack(side="left")
        ttk.Radiobutton(hr, text="Left hand", value="Left", variable=self.var_hand).pack(side="left", padx=12)
        ttk.Label(
            self.body, foreground="#555", wraplength=int(330 * self.app.ui_scale), justify="left",
            text="Tip: the preview is a mirror image. Your right hand should appear on the right.",
        ).pack(anchor="w", pady=(10, 0))
        if self._cams:
            self._fill_cams()
        else:
            self._scan()

    def _scan(self):
        self.btn_scan.config(state="disabled")
        self.btn_next.config(state="disabled")
        self.lbl_status.config(text="Looking for cameras...")
        self.app.scan_cameras(self._scanned)

    def _scanned(self, cams):
        if not self.winfo_exists() or self.step != 0:
            return
        self._cams = cams
        self.btn_scan.config(state="normal")
        self.btn_next.config(state="normal")
        self._fill_cams()

    def _fill_cams(self):
        if not self._cams:
            self.lbl_status.config(text="No camera found. Plug one in and press 'Scan cameras'.")
            self.cmb_cam.config(values=[])
            return
        self.cmb_cam.config(values=[f"Camera {i}" for i in self._cams])
        cur = self.app.cfg.data["camera_index"]
        idx = cur if cur in self._cams else self._cams[0]
        self.var_cam.set(f"Camera {idx}")
        self.lbl_status.config(text="Camera ready")
        self._camera_picked()

    def _camera_picked(self):
        try:
            idx = int(self.var_cam.get().split()[-1])
        except (ValueError, IndexError):
            return
        self.app.use_camera(idx)

    def _apply_step0(self):
        if not self._cams:
            messagebox.showwarning("No camera", "No camera was found.", parent=self)
            return False
        self.app.cfg.data["hand"] = self.var_hand.get()
        self.app.cfg.save()
        if not self.app.tracker.running:
            self.app.tracker.start()
        return True

    # -- step 1: hand calibration
    def _step1(self):
        hand = self.app.cfg.data["hand"].lower()
        self.lbl_info.config(
            text=f"Hold your {hand} hand open in front of the camera, palm facing the camera, "
                 "fingers spread, at the distance you normally sit from the screen. "
                 "The app measures your hand size so it can ignore hands that are too far away."
        )
        self.btn_cal = ttk.Button(self.body, text="Start calibration", command=self._calibrate)
        self.btn_cal.pack(anchor="w")
        ratio = self.app.cfg.data["calibration"]["palm_ratio"]
        self.lbl_cal = ttk.Label(self.body, text="Calibrated" if ratio else "Not calibrated yet",
                                 foreground="#0a7a2f" if ratio else "#a00")
        self.lbl_cal.pack(anchor="w", pady=8)

    def _calibrate(self):
        self.btn_cal.config(state="disabled")
        self._set_busy(True)
        self._capture = run_capture(
            self, self.app.tracker, 30, 10.0, 3,
            lambda t: self.lbl_status.config(text=t),
            lambda v: self.progress.config(value=v),
            self._calibrated,
        )

    def _calibrated(self, ok, samples):
        self._set_busy(False)
        self.btn_cal.config(state="normal")
        if not ok:
            self.lbl_status.config(text="Hand not detected - check the light and the chosen hand")
            return
        ratio = float(np.median([s["ratio"] for s in samples]))
        self.app.cfg.data["calibration"]["palm_ratio"] = ratio
        self.app.cfg.save()
        self.lbl_cal.config(text="Calibrated", foreground="#0a7a2f")
        self.lbl_status.config(text="Hand size measured")

    # -- step 2: cursor area
    def _step2(self):
        self.lbl_info.config(
            text="Choose the box your hand will move in to steer the cursor. "
                 "Point with your index finger to each corner of the comfortable area "
                 "(shown as the yellow box in the preview afterwards). "
                 "You can skip this if you do not plan to move the cursor."
        )
        self._corners = []
        self.btn_c1 = ttk.Button(self.body, text="Capture TOP-LEFT corner", command=lambda: self._corner(0))
        self.btn_c1.pack(anchor="w")
        self.btn_c2 = ttk.Button(self.body, text="Capture BOTTOM-RIGHT corner", command=lambda: self._corner(1),
                                 state="disabled")
        self.btn_c2.pack(anchor="w", pady=6)
        self.lbl_corner = ttk.Label(self.body, text="")
        self.lbl_corner.pack(anchor="w")
        self.btn_skip.pack(side="left")

    def _corner(self, which):
        self.btn_c1.config(state="disabled")
        self.btn_c2.config(state="disabled")
        self._set_busy(True)
        self._capture = run_capture(
            self, self.app.tracker, 20, 8.0, 3,
            lambda t: self.lbl_status.config(text=t),
            lambda v: self.progress.config(value=v),
            lambda ok, samples: self._corner_done(which, ok, samples),
        )

    def _corner_done(self, which, ok, samples):
        self._set_busy(False)
        if not ok:
            self.lbl_status.config(text="Hand not detected - try again")
            (self.btn_c1 if which == 0 else self.btn_c2).config(state="normal")
            if which == 1:
                self.btn_c1.config(state="normal")
            return
        tips = np.array([s["tip"] for s in samples])
        point = np.median(tips, axis=0)
        if which == 0:
            self._corners = [point]
            self.btn_c2.config(state="normal")
            self.lbl_corner.config(text="Top-left captured")
            self.lbl_status.config(text="Now the bottom-right corner")
            return
        p0, p1 = self._corners[0], point
        x0, x1 = sorted([float(p0[0]), float(p1[0])])
        y0, y1 = sorted([float(p0[1]), float(p1[1])])
        if x1 - x0 < 0.12 or y1 - y0 < 0.12:
            self.lbl_corner.config(text="The area is too small - try again with a wider reach.")
            self.btn_c1.config(state="normal")
            return
        rect = [max(0.0, x0), max(0.0, y0), min(1.0, x1), min(1.0, y1)]
        self.app.cfg.data["calibration"]["cursor_rect"] = [round(v, 4) for v in rect]
        self.app.cfg.save()
        self.lbl_corner.config(text="Cursor area saved")
        self.lbl_status.config(text="Done")
        self.btn_c1.config(state="normal")

    # -- step 3: gestures
    def _step3(self):
        self.lbl_info.config(
            text="Register the gestures you want. For each one: pick a name, choose what it does, "
                 "then show the pose to the camera. You can add more at any time from the main window."
        )
        cols = ("name", "action")
        self.tree = ttk.Treeview(self.body, columns=cols, show="headings", height=7)
        self.tree.heading("name", text="Gesture")
        self.tree.heading("action", text="Action")
        self.tree.column("name", width=110)
        self.tree.column("action", width=230)
        self.tree.pack(fill="x")
        ttk.Button(self.body, text="Add gesture...", command=self._add_gesture).pack(anchor="w", pady=8)
        self._refresh_tree()

    def _refresh_tree(self):
        for i in self.tree.get_children():
            self.tree.delete(i)
        for g in self.app.cfg.gestures:
            self.tree.insert("", "end", values=(g["name"], ACTION_LABEL.get(g["action"], g["action"])))

    def _add_gesture(self):
        GestureDialog(self.app, on_saved=self._refresh_tree)

    def _finish(self):
        if not self.app.cfg.gestures:
            if not messagebox.askyesno(
                "No gestures yet", "You have not registered any gesture. Finish anyway?", parent=self
            ):
                return
        self.finished = True
        self.app.cfg.data["setup_done"] = True
        self.app.cfg.save()
        self.app.tracker.reload()
        self.app.setup_finished()
        self.destroy()


# ---------------------------------------------------------------- main window
class App(tk.Tk):
    def __init__(self, minimized=False):
        super().__init__()
        self.title("Hand Gesture Control")
        try:
            self.iconbitmap(resource_path("assets/icon.ico"))
        except Exception:
            pass
        self.ui_scale = max(1.0, self.winfo_fpixels("1i") / 96.0)
        self.cfg = Config.load()
        self.tracker = Tracker(self.cfg)
        self.tracker.reload()
        self.tracker.actions_enabled = bool(self.cfg.data["settings"]["actions_on_start"])
        self._previews = []
        self._save_job = None
        self._scan_busy = False
        self._quitting = False

        self._build()
        self.protocol("WM_DELETE_WINDOW", self.quit_app)
        HotkeyListener(self.tracker.request_toggle_actions).start()

        if not self.cfg.data["setup_done"]:
            self.after(300, lambda: SetupWizard(self, first_run=True))
        else:
            self.tracker.start()
            if minimized:
                self.after(200, self.iconify)
        self.after(33, self._poll)

    # -- preview registry
    def register_preview(self, canvas):
        self._previews.append(canvas)

    def unregister_preview(self, canvas):
        if canvas in self._previews:
            self._previews.remove(canvas)

    # -- camera handling
    def use_camera(self, index):
        if index != self.cfg.data["camera_index"] or not self.tracker.running:
            self.cfg.data["camera_index"] = index
            self.cfg.save()
            self.tracker.restart()

    def scan_cameras(self, callback):
        if self._scan_busy:
            return
        self._scan_busy = True
        was_running = self.tracker.running
        self.tracker.stop()
        result = queue.Queue()
        threading.Thread(target=lambda: result.put(list_cameras()), daemon=True).start()

        def check():
            try:
                cams = result.get_nowait()
            except queue.Empty:
                self.after(150, check)
                return
            self._scan_busy = False
            if was_running and cams:
                self.tracker.start()
            callback(cams)

        check()

    def setup_finished(self):
        self.tracker.reload()
        self._refresh_gestures()
        self.var_hand.set(self.cfg.data["hand"])
        if not self.tracker.running:
            self.tracker.start()

    def quit_app(self):
        if self._quitting:
            return
        self._quitting = True
        try:
            self.cfg.save()
            self.tracker.stop()
        finally:
            self.destroy()

    # -- layout
    def _build(self):
        style = ttk.Style(self)
        for theme in ("vista", "clam"):
            if theme in style.theme_names():
                style.theme_use(theme)
                break
        style.configure(".", font=FONT)
        sc = self.ui_scale

        top = ttk.Frame(self, padding=(12, 10))
        top.pack(fill="x")
        self.btn_cam = ttk.Button(top, text="Stop camera", command=self._toggle_camera)
        self.btn_cam.pack(side="left")
        self.btn_act = ttk.Button(top, text="Pause actions", command=self.tracker.request_toggle_actions)
        self.btn_act.pack(side="left", padx=8)
        self.lbl_state = ttk.Label(top, text="", font=FONT_BOLD)
        self.lbl_state.pack(side="left", padx=10)

        body = ttk.Frame(self, padding=(12, 0, 12, 12))
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body)
        left.pack(side="left", anchor="n")
        self.preview = PreviewCanvas(left, int(480 * sc), int(360 * sc))
        self.preview.pack()
        self.register_preview(self.preview)
        self.lbl_detect = ttk.Label(left, text="", font=FONT_BIG)
        self.lbl_detect.pack(anchor="w", pady=(8, 0))
        self.lbl_last = ttk.Label(left, text="", foreground="#555")
        self.lbl_last.pack(anchor="w")
        ttk.Label(
            left, foreground="#555", wraplength=int(480 * sc), justify="left",
            text="Ctrl+Alt+G pauses / resumes gesture control from anywhere. "
                 "Minimize this window to keep it running in the background; close it to quit.",
        ).pack(anchor="w", pady=(8, 0))

        tabs = ttk.Notebook(body)
        tabs.pack(side="left", fill="both", expand=True, padx=(12, 0))
        self._build_gestures_tab(tabs)
        self._build_settings_tab(tabs)

    def _build_gestures_tab(self, tabs):
        f = ttk.Frame(tabs, padding=10)
        tabs.add(f, text="  Gestures  ")
        cols = ("name", "action", "samples")
        self.tree = ttk.Treeview(f, columns=cols, show="headings", height=14)
        for c, t, wdt in (("name", "Gesture", 120), ("action", "Action", 260), ("samples", "Samples", 70)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=int(wdt * self.ui_scale))
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda e: self._edit_gesture())
        row = ttk.Frame(f)
        row.pack(fill="x", pady=(10, 0))
        ttk.Button(row, text="Add gesture...", command=self._add_gesture).pack(side="left")
        ttk.Button(row, text="Edit / re-record", command=self._edit_gesture).pack(side="left", padx=6)
        ttk.Button(row, text="Delete", command=self._delete_gesture).pack(side="left")
        self._refresh_gestures()

    def _build_settings_tab(self, tabs):
        f = ttk.Frame(tabs, padding=12)
        tabs.add(f, text="  Settings  ")
        s = self.cfg.data["settings"]

        ttk.Label(f, text="Camera", font=FONT_BOLD).grid(row=0, column=0, sticky="w")
        crow = ttk.Frame(f)
        crow.grid(row=0, column=1, sticky="w", pady=3)
        self.var_cam = tk.StringVar(value=f"Camera {self.cfg.data['camera_index']}")
        self.cmb_cam = ttk.Combobox(crow, textvariable=self.var_cam, state="readonly", width=14,
                                    values=[f"Camera {i}" for i in range(5)])
        self.cmb_cam.pack(side="left")
        self.cmb_cam.bind("<<ComboboxSelected>>", self._camera_changed)

        ttk.Label(f, text="Hand", font=FONT_BOLD).grid(row=1, column=0, sticky="w")
        self.var_hand = tk.StringVar(value=self.cfg.data["hand"])
        hc = ttk.Combobox(f, textvariable=self.var_hand, state="readonly", width=14,
                          values=["Right", "Left", "Any"])
        hc.grid(row=1, column=1, sticky="w", pady=3)
        hc.bind("<<ComboboxSelected>>", lambda e: self._set_top("hand", self.var_hand.get()))

        ttk.Label(f, text="Tracking quality", font=FONT_BOLD).grid(row=2, column=0, sticky="w")
        self.var_quality = tk.StringVar(value="Accurate" if s["model_complexity"] else "Fast")
        qc = ttk.Combobox(f, textvariable=self.var_quality, state="readonly", width=14,
                          values=["Accurate", "Fast"])
        qc.grid(row=2, column=1, sticky="w", pady=3)
        qc.bind("<<ComboboxSelected>>", self._quality_changed)

        r = 3
        for key, label, lo, hi, res in (
            ("tolerance", "Match tolerance (higher = more forgiving)", 0.3, 1.6, 0.05),
            ("smoothing", "Cursor smoothing", 0.0, 0.9, 0.05),
            ("stable_frames", "Hold time before trigger (frames)", 2, 20, 1),
            ("cooldown", "Cooldown between triggers (seconds)", 0.2, 5.0, 0.1),
        ):
            ttk.Label(f, text=label, font=FONT_BOLD).grid(row=r, column=0, sticky="w", pady=(8, 0))
            var = tk.DoubleVar(value=s[key])
            scale = tk.Scale(f, from_=lo, to=hi, resolution=res, orient="horizontal", length=int(220 * self.ui_scale),
                             variable=var, showvalue=True,
                             command=lambda v, k=key: self._set_setting(k, v))
            scale.grid(row=r, column=1, sticky="w")
            r += 1

        self.var_gate = tk.BooleanVar(value=s["distance_gate"])
        ttk.Checkbutton(f, text="Ignore hands much farther / closer than calibrated", variable=self.var_gate,
                        command=lambda: self._set_setting("distance_gate", self.var_gate.get())
                        ).grid(row=r, column=0, columnspan=2, sticky="w", pady=(10, 0))
        r += 1
        self.var_onstart = tk.BooleanVar(value=s["actions_on_start"])
        ttk.Checkbutton(f, text="Run gesture actions as soon as the app starts", variable=self.var_onstart,
                        command=lambda: self._set_setting("actions_on_start", self.var_onstart.get())
                        ).grid(row=r, column=0, columnspan=2, sticky="w")
        r += 1
        if IS_WIN and getattr(sys, "frozen", False):
            self.var_auto = tk.BooleanVar(value=False)
            ttk.Checkbutton(f, text="Start with Windows (minimized)", variable=self.var_auto,
                            command=self._autostart_changed).grid(row=r, column=0, columnspan=2, sticky="w")
            r += 1
        ttk.Button(f, text="Run hand setup again...", command=lambda: SetupWizard(self, first_run=False)
                   ).grid(row=r, column=0, columnspan=2, sticky="w", pady=(14, 0))

    # -- settings callbacks
    def _schedule_save(self):
        if self._save_job:
            self.after_cancel(self._save_job)
        self._save_job = self.after(600, self.cfg.save)

    def _set_setting(self, key, value):
        if key in ("stable_frames",):
            value = int(float(value))
        elif isinstance(value, str):
            value = float(value)
        self.cfg.data["settings"][key] = value
        self._schedule_save()

    def _set_top(self, key, value):
        self.cfg.data[key] = value
        self._schedule_save()

    def _quality_changed(self, _e):
        self.cfg.data["settings"]["model_complexity"] = 1 if self.var_quality.get() == "Accurate" else 0
        self.cfg.save()
        if self.tracker.running:
            self.tracker.restart()

    def _camera_changed(self, _e):
        self.use_camera(int(self.var_cam.get().split()[-1]))

    def _autostart_changed(self):
        try:
            start_with_windows(self.var_auto.get())
        except Exception as exc:
            messagebox.showerror("Start with Windows", f"Could not change the setting:\n{exc}")
            self.var_auto.set(not self.var_auto.get())

    # -- gestures tab callbacks
    def _refresh_gestures(self):
        for i in self.tree.get_children():
            self.tree.delete(i)
        for g in self.cfg.gestures:
            label = ACTION_LABEL.get(g["action"], g["action"])
            if g.get("param"):
                label += f"  [{g['param']}]"
            self.tree.insert("", "end", iid=g["id"], values=(g["name"], label, len(g["samples"])))

    def _selected(self):
        sel = self.tree.selection()
        return self.cfg.find(sel[0]) if sel else None

    def _add_gesture(self):
        if not self.tracker.running:
            self.tracker.start()
        GestureDialog(self, on_saved=self._refresh_gestures)

    def _edit_gesture(self):
        g = self._selected()
        if g is None:
            messagebox.showinfo("Select a gesture", "Select a gesture in the list first.")
            return
        if not self.tracker.running:
            self.tracker.start()
        GestureDialog(self, gesture=g, on_saved=self._refresh_gestures)

    def _delete_gesture(self):
        g = self._selected()
        if g is None:
            return
        if messagebox.askyesno("Delete gesture", f"Delete '{g['name']}'?"):
            self.cfg.remove_gesture(g["id"])
            self.cfg.save()
            self.tracker.reload()
            self._refresh_gestures()

    # -- camera / actions buttons
    def _toggle_camera(self):
        if self.tracker.running:
            self.tracker.stop()
        else:
            self.tracker.start()

    # -- periodic UI refresh
    def _poll(self):
        delay = 33
        try:
            iconic = self.state() == "iconic"
            self.tracker.want_frame = not iconic
            if iconic:
                delay = 300
            else:
                fid, frame = self.tracker.get_frame()
                for p in list(self._previews):
                    if p.winfo_exists() and p.winfo_viewable():
                        p.show(fid, frame if self.tracker.running else None)
                self._update_status()
        except Exception:
            pass
        finally:
            if not self._quitting:
                self.after(delay, self._poll)

    def _update_status(self):
        st = self.tracker.status
        running = self.tracker.running
        self.btn_cam.config(text="Stop camera" if running else "Start camera")
        on = self.tracker.actions_enabled
        self.btn_act.config(text="Pause actions" if on else "Resume actions")
        if st.get("error"):
            self.lbl_state.config(text=st["error"], foreground="#a00")
        elif not running:
            self.lbl_state.config(text="Camera off", foreground="#555")
        else:
            self.lbl_state.config(
                text=("Actions ON" if on else "Actions PAUSED") + f"   ({st['fps']:.0f} fps)",
                foreground="#0a7a2f" if on else "#b36b00",
            )
        names = self.tracker._names
        if not running:
            text = ""
        elif not st["hand"]:
            text = "No hand detected"
        elif st["active"]:
            text = f"Gesture: {names.get(st['active'], '?')}"
        elif st["raw"]:
            text = f"Detecting: {names.get(st['raw'], '?')}..."
        else:
            text = st["note"] or "Hand visible"
        self.lbl_detect.config(text=text)
        self.lbl_last.config(text=st.get("last_action", ""))
