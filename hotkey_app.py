"""Prompt Translator - HOTKEY edition (Windows).

Run it (or double-click run_hotkey.bat) and leave the window open in the background.

  Ctrl+Shift+Space  -> start recording, press again to stop. It then transcribes,
                       rewrites, and PASTES the prompt into whatever text box has focus.
  Ctrl+Alt+Space    -> cycle the target:  Auto -> Chat AI -> Coding Agent -> Auto ...
  Ctrl+Alt+S        -> open the settings window (badge position, badge on/off, beeps)

A small badge on screen shows what it is doing (recording, thinking, pasted). The badge never takes focus, so your paste always goes where you were typing.
It never presses Enter. You read the prompt and send it yourself.
Press Ctrl+C in this window to quit.
"""

import ctypes
import json
import os
import queue
import signal
import threading
import time
import tkinter as tk
import winsound
from ctypes import wintypes

import keyboard
import numpy as np
import pyperclip
import sounddevice as sd

import app  # reuses SYSTEM_PROMPT, the Claude/Gemini call, and Whisper from app.py

# ---- settings you may want to change ----------------------------------------
HOTKEY = "ctrl+shift+space"          # start / stop recording
TARGET_HOTKEY = "ctrl+alt+space"     # cycle the target
SETTINGS_HOTKEY = "ctrl+alt+s"       # open the settings window
TARGETS = ["Auto", "Chat AI", "Coding Agent"]
SAMPLE_RATE = 16000
MIN_SECONDS = 0.6                    # ignore accidental taps
TAIL_SECONDS = 0.5                   # keep recording this long after you press stop
# -----------------------------------------------------------------------------

# Saved by the settings window (Ctrl+Alt+S) into settings.json next to this file.
POSITIONS = ["Top left", "Top center", "Top right", "Bottom left", "Bottom center", "Bottom right"]
DEFAULT_SETTINGS = {"show_badge": True, "position": "Bottom center", "beeps": True}
SETTINGS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "settings.json")


def load_settings():
    s = dict(DEFAULT_SETTINGS)
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            saved = json.load(f)
        if saved.get("position") in POSITIONS:
            s["position"] = saved["position"]
        for k in ("show_badge", "beeps"):
            if isinstance(saved.get(k), bool):
                s[k] = saved[k]
    except (OSError, ValueError):
        pass
    return s


def save_settings():
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(SETTINGS, f, indent=2)


SETTINGS = load_settings()

RED, AMBER, GREEN, BLUE = "#c62828", "#b26a00", "#2e7d32", "#1565c0"

_lock = threading.Lock()
_recording = False
_busy = False
_ready = False
_frames = []
_stream = None
_target_index = 0
OV = None  # the Overlay, created in main


def current_target():
    return TARGETS[_target_index]


# =============================================================================
# On-screen badge. A small borderless, always-on-top, click-through window that
# is marked "no activate" so it can never steal keyboard focus from your app.
# =============================================================================
class Overlay:
    GWL_EXSTYLE = -20
    WS_EX_TRANSPARENT = 0x00000020   # clicks pass through it
    WS_EX_TOOLWINDOW = 0x00000080    # no taskbar button / alt-tab entry
    WS_EX_NOACTIVATE = 0x08000000    # never takes focus

    def __init__(self):
        self.q = queue.Queue()
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.93)
        self.label = tk.Label(
            self.root, text="", font=("Segoe UI", 13, "bold"), fg="white", bg="#333333", padx=18, pady=9
        )
        self.label.pack()
        self.root.update_idletasks()
        self._make_non_activating()
        self.root.withdraw()
        self._hide_job = None
        self.root.after(50, self._poll)

    def _make_non_activating(self):
        u = ctypes.windll.user32
        u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        u.GetWindowLongW.restype = ctypes.c_long
        u.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        u.GetParent.argtypes = [wintypes.HWND]
        u.GetParent.restype = wintypes.HWND
        wid = self.root.winfo_id()
        for hwnd in {wid, u.GetParent(wid) or wid}:
            style = u.GetWindowLongW(hwnd, self.GWL_EXSTYLE)
            u.SetWindowLongW(
                hwnd,
                self.GWL_EXSTYLE,
                style | self.WS_EX_NOACTIVATE | self.WS_EX_TOOLWINDOW | self.WS_EX_TRANSPARENT,
            )

    # ---- thread-safe API (call from any thread) ----
    def show(self, text, color, ms=None):
        self.q.put(("show", text, color, ms))

    def hide(self):
        self.q.put(("hide",))

    def open_settings(self):
        self.q.put(("settings",))

    # ---- runs on the tkinter thread only ----
    def _poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                if msg[0] == "show":
                    self._show(*msg[1:])
                elif msg[0] == "settings":
                    self._settings_window()
                elif msg[0] == "quit":
                    self.root.quit()
                    return
                else:
                    self._hide()
        except queue.Empty:
            pass
        self.root.after(50, self._poll)

    def _show(self, text, color, ms, force=False):
        if not SETTINGS["show_badge"] and not force:
            return
        if self._hide_job:
            self.root.after_cancel(self._hide_job)
            self._hide_job = None
        self.label.config(text=text, bg=color)
        self.root.update_idletasks()
        w, h = self.label.winfo_reqwidth(), self.label.winfo_reqheight()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        pos = SETTINGS["position"]
        x = 40 if "left" in pos else sw - w - 40 if "right" in pos else (sw - w) // 2
        y = 60 if pos.startswith("Top") else sh - h - 110
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.root.deiconify()
        self.root.attributes("-topmost", True)
        if ms:
            self._hide_job = self.root.after(ms, self._hide)

    def _hide(self):
        self._hide_job = None
        self.root.withdraw()

    def _settings_window(self):
        from tkinter import ttk

        if getattr(self, "_settings_win", None) and self._settings_win.winfo_exists():
            self._settings_win.lift()
            return
        win = self._settings_win = tk.Toplevel(self.root)
        win.title("Prompt Translator - settings")
        win.attributes("-topmost", True)
        win.resizable(False, False)
        frm = ttk.Frame(win, padding=16)
        frm.pack()

        show_var = tk.BooleanVar(value=SETTINGS["show_badge"])
        beep_var = tk.BooleanVar(value=SETTINGS["beeps"])
        pos_var = tk.StringVar(value=SETTINGS["position"])

        ttk.Checkbutton(frm, text="Show the on-screen badge", variable=show_var).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        ttk.Label(frm, text="Badge position:").grid(row=1, column=0, sticky="w")
        box = ttk.Combobox(frm, textvariable=pos_var, values=POSITIONS, state="readonly", width=16)
        box.grid(row=1, column=1, padx=(8, 0), pady=(0, 8))
        ttk.Checkbutton(frm, text="Play beeps", variable=beep_var).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(0, 8))

        def apply(_event=None, preview=True):
            SETTINGS["show_badge"] = show_var.get()
            SETTINGS["position"] = pos_var.get()
            SETTINGS["beeps"] = beep_var.get()
            if preview:
                self._show("Badge preview", BLUE, 1500, force=True)

        def save():
            apply(preview=False)
            save_settings()
            win.destroy()

        box.bind("<<ComboboxSelected>>", apply)
        row = ttk.Frame(frm)
        row.grid(row=3, column=0, columnspan=2, sticky="e")
        ttk.Button(row, text="Save", command=save).pack(side="right")
        ttk.Button(row, text="Cancel", command=lambda: (self._reload_settings(), win.destroy())).pack(
            side="right", padx=(0, 8))
        win.protocol("WM_DELETE_WINDOW", lambda: (self._reload_settings(), win.destroy()))

    def _reload_settings(self):
        SETTINGS.update(load_settings())


def say(text, color, ms=None):
    if OV:
        OV.show(text, color, ms)


# =============================================================================
# Sounds
# =============================================================================
def beep(freq, ms=120):
    """Play a short tone through your default speakers/headphones (non-blocking)."""
    if not SETTINGS["beeps"]:
        return
    try:
        t = np.linspace(0, ms / 1000, int(44100 * ms / 1000), endpoint=False)
        tone = (0.25 * np.sin(2 * np.pi * freq * t)).astype("float32")
        fade = np.linspace(1, 0, len(tone)) ** 0.5  # avoids a click at the end
        sd.play(tone * fade, 44100)
    except Exception:  # noqa: BLE001
        threading.Thread(target=winsound.Beep, args=(int(freq), ms), daemon=True).start()


# =============================================================================
# Recording + pipeline
# =============================================================================
def _on_audio(indata, frames, time_info, status):
    _frames.append(indata.copy())


def _start():
    global _recording, _stream
    _frames.clear()
    try:
        _stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=_on_audio)
        _stream.start()
    except Exception as e:  # noqa: BLE001
        print(f"[error] couldn't open the microphone: {e}")
        say("✗ Can't open the microphone", RED, 3000)
        beep(300, 400)
        return
    _recording = True
    beep(1000)
    say(f"● Recording  ·  {current_target()}", RED)
    print(f"[recording] target={current_target()}. Press the hotkey again when done")


def _stop():
    global _recording, _busy, _stream
    _recording = False
    time.sleep(TAIL_SECONDS)  # keep listening briefly so the end of your last word isn't cut off
    _stream.stop()
    _stream.close()
    _stream = None
    beep(500)
    audio = np.concatenate(_frames).flatten() if _frames else np.zeros(0, dtype="float32")
    if len(audio) < SAMPLE_RATE * MIN_SECONDS:
        print("[skipped] too short")
        say("Too short, ignored", BLUE, 1200)
        return
    _busy = True
    say(f"… Thinking  ·  {current_target()}", AMBER)
    threading.Thread(target=_process, args=(audio, current_target()), daemon=True).start()


def _process(audio, target):
    global _busy
    try:
        t0 = time.time()
        text = app.transcribe(audio)
        t1 = time.time()
        if not text:
            print("[skipped] couldn't hear any speech")
            say("Couldn't hear anything", BLUE, 2000)
            beep(300, 300)
            return
        print(f"[heard] {text}")
        detected, prompt, feedback = app.rewrite(text, target)
        t2 = time.time()
        pyperclip.copy(prompt)
        time.sleep(0.1)
        keyboard.send("ctrl+v")  # paste only; never presses Enter
        beep(1400, 150)
        short = detected.split(" - ")[0].strip()
        say(f"✓ Pasted  ·  {short}", GREEN, 1800)
        print(f"[target] {detected}\n[feedback] {feedback}")
        print(f"[timing] transcribe {t1 - t0:.1f}s, rewrite {t2 - t1:.1f}s\n")
    except Exception as e:  # noqa: BLE001
        print(f"[error] {e}")
        say("✗ Error (see terminal window)", RED, 3500)
        beep(300, 400)
    finally:
        _busy = False


def toggle():
    with _lock:
        if not _ready:
            say("Still loading the speech model...", AMBER, 1500)
            return
        if _busy:
            print("[busy] still working on the last one")
            say("Still working on the last one", AMBER, 1500)
            return
        if _recording:
            _stop()
        else:
            _start()


def cycle_target():
    global _target_index
    with _lock:
        if _recording or _busy:
            say("Can't change target right now", BLUE, 1200)
            return
        _target_index = (_target_index + 1) % len(TARGETS)
        say(f"Target: {current_target()}", BLUE, 1500)
        print(f"[target] now {current_target()}")


def _load_model_then_ready():
    global _ready
    say("Loading speech model...", AMBER)
    app.load_whisper()
    _ready = True
    beep(800, 100)
    say("Ready  ·  Ctrl+Shift+Space to record", GREEN, 2500)
    print(
        f"Ready. {HOTKEY.upper()} = record/stop.  {TARGET_HOTKEY.upper()} = change target.  "
        f"{SETTINGS_HOTKEY.upper()} = settings.  Ctrl+C here to quit."
    )


if __name__ == "__main__":
    print("Loading speech model (first time downloads ~150 MB)...")
    OV = Overlay()
    keyboard.add_hotkey(HOTKEY, toggle)
    keyboard.add_hotkey(TARGET_HOTKEY, cycle_target)
    keyboard.add_hotkey(SETTINGS_HOTKEY, OV.open_settings)
    threading.Thread(target=_load_model_then_ready, daemon=True).start()
    # Ctrl+C inside a tkinter loop is unreliable, so turn it into a clean "quit" message.
    signal.signal(signal.SIGINT, lambda *_: OV.q.put(("quit",)))
    try:
        OV.root.mainloop()  # the badge lives on this thread; hotkeys run on their own threads
    except KeyboardInterrupt:
        pass
    finally:
        keyboard.unhook_all()
        print("\nStopped. You can close this window.")
