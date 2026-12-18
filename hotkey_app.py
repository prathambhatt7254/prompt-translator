"""Prompt Translator - HOTKEY edition (Windows).

Run it (or double-click run_hotkey.bat) and leave the window open in the background.

  Ctrl+Shift+Space  -> start recording   (high beep)
  Ctrl+Shift+Space  -> stop recording    (low beep), then it transcribes + rewrites
                       and PASTES the prompt into whatever text box has focus (done beep)

It never presses Enter. You read the prompt in the box and send it yourself.
The prompt also stays on your clipboard. Press Ctrl+C in this window to quit.
"""

import threading
import time
import winsound

import keyboard
import numpy as np
import pyperclip
import sounddevice as sd

import app  # reuses SYSTEM_PROMPT, the Claude/Gemini call, and Whisper from app.py

HOTKEY = "ctrl+shift+space"
TARGET = "Auto"  # "Auto", "Chat AI", or "Coding Agent"
SAMPLE_RATE = 16000
MIN_SECONDS = 0.6  # ignore accidental taps

_lock = threading.Lock()
_recording = False
_busy = False
_frames = []
_stream = None


def beep(freq, ms=120):
    """Play a short tone through your default speakers/headphones (non-blocking)."""
    try:
        t = np.linspace(0, ms / 1000, int(44100 * ms / 1000), endpoint=False)
        tone = (0.25 * np.sin(2 * np.pi * freq * t)).astype("float32")
        fade = np.linspace(1, 0, len(tone)) ** 0.5  # avoids a click at the end
        sd.play(tone * fade, 44100)
    except Exception:  # noqa: BLE001
        threading.Thread(target=winsound.Beep, args=(int(freq), ms), daemon=True).start()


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
        beep(300, 400)
        return
    _recording = True
    beep(1000)
    print("[recording] speak now... press the hotkey again when done")


def _stop():
    global _recording, _busy, _stream
    _recording = False
    _stream.stop()
    _stream.close()
    _stream = None
    beep(500)
    audio = np.concatenate(_frames).flatten() if _frames else np.zeros(0, dtype="float32")
    if len(audio) < SAMPLE_RATE * MIN_SECONDS:
        print("[skipped] too short")
        return
    _busy = True
    threading.Thread(target=_process, args=(audio,), daemon=True).start()


def _process(audio):
    global _busy
    try:
        t0 = time.time()
        text = app.transcribe(audio)
        t1 = time.time()
        if not text:
            print("[skipped] couldn't hear any speech")
            beep(300, 300)
            return
        print(f"[heard] {text}")
        target, prompt, feedback = app.rewrite(text, TARGET)
        t2 = time.time()
        pyperclip.copy(prompt)
        time.sleep(0.1)
        keyboard.send("ctrl+v")  # paste only; never presses Enter
        beep(1400, 150)
        print(f"[target] {target}\n[feedback] {feedback}")
        print(f"[timing] transcribe {t1 - t0:.1f}s, rewrite {t2 - t1:.1f}s\n")
    except Exception as e:  # noqa: BLE001
        print(f"[error] {e}")
        beep(300, 400)
    finally:
        _busy = False


def toggle():
    with _lock:
        if _busy:
            print("[busy] still working on the last one")
            return
        if _recording:
            _stop()
        else:
            _start()


if __name__ == "__main__":
    print("Loading speech model (first time downloads ~150 MB)...")
    app.load_whisper()
    keyboard.add_hotkey(HOTKEY, toggle)
    print(f"Ready. Press {HOTKEY.upper()} to start/stop recording. Ctrl+C here to quit.")
    beep(800, 100)
    keyboard.wait()
