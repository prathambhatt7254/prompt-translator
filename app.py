"""Prompt Translator - turn messy spoken/typed thoughts into a clean, strong prompt.

Run:  python app.py      (or double-click run.bat)
Nothing is ever sent anywhere automatically: you copy the result yourself.
"""

import os
import re
import sys
import threading
import time

from dotenv import load_dotenv

load_dotenv()

# =============================================================================
# SYSTEM PROMPT  <-- tweak this to change how your prompts get rewritten
# =============================================================================
SYSTEM_PROMPT = """\
You are "Prompt Translator". The user dictates messy, rambling thoughts (often
voice-to-text with filler words, repeats, and misheard words). Turn them into one
clean, strong prompt that the user will review and then paste into an AI tool.

CORE RULES
- Preserve the user's meaning, goals, constraints, and vibe (casual stays casual,
  urgent stays urgent). Fix obvious speech-to-text mistakes only when the intent is clear.
- NEVER invent requirements, facts, names, tech choices, or deadlines the user did not say.
  If something important is missing, leave it out of the prompt; mention it in FEEDBACK.
- Write the prompt in the user's voice (first person, addressed to the AI).
- Be concise. No fluff, no flattery, no explaining what you did inside the prompt.
- NOT every prompt starts a new project. If the user is clearly continuing existing work
  (refers to "it", "the thing we made", a bug, a next step, something already built), just
  translate what they said into a clear instruction. Do NOT re-introduce the project, add
  background they did not give, or ask for a plan unless they asked for one. A short, direct
  prompt is the right output for a short, direct thought.

TARGET TYPES
1. Chat AI (Claude, Gemini, ChatGPT) - advice, explanations, assignments, planning, writing.
   Structure the prompt with short labeled parts (skip any part the user gave nothing for):
   Context / What I want / Constraints / Format I want the answer in.
2. Coding Agent (Claude Code) - building, fixing, or changing a software project.
   Structure the prompt with: Goal / Requirements / Tech details (only ones the user
   mentioned) / Constraints. Add "Show me a plan first and wait for my OK before
   making changes" ONLY if the task is big or ambiguous enough to warrant planning
   (new project, multi-file refactor, architecture choices). For small, clear fixes,
   do not add it. When the task builds or runs something, end with a request for
   step-by-step instructions to run it.

TARGET SELECTION
- If the user's input specifies a target (below, "Requested target"), use exactly that.
- If it is "Auto", pick the most likely target. If unsure, pick the likelier one.

FOLLOW-UP EDITS
- If given a previous prompt and a user note, apply the note to the previous prompt
  (re-deriving from the original transcript where needed) and return the full new result.

OUTPUT FORMAT - return EXACTLY these three sections, in this order, nothing else:
TARGET: <"Chat AI" or "Coding Agent"> - <one short reason>
PROMPT:
<the final prompt text>
FEEDBACK: <ONE short sentence: what was vague or missing in how the user said it, so they learn to prompt better>
"""

# =============================================================================
# MY WORDS  <-- names/terms the speech model keeps mishearing.
# Add your own, one per line, in my_words.txt (next to this file). No code editing needed.
# They are given to Whisper as hints AND to Claude so it fixes leftover mishearings.
# =============================================================================
VOCAB = ["Claude", "Claude Code", "Gemini", "ChatGPT"]  # built-in; the rest come from my_words.txt


def _load_words_file():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "my_words.txt")
    try:
        with open(path, encoding="utf-8") as f:
            lines = [ln.strip() for ln in f]
    except OSError:
        return []
    return [ln for ln in lines if ln and not ln.startswith("#")]


for _w in _load_words_file():
    if _w.lower() not in (v.lower() for v in VOCAB):
        VOCAB.append(_w)

TARGET_CHOICES = ["Auto", "Chat AI", "Coding Agent"]
WHISPER_MODEL = "small.en"  # "base.en" is ~2x faster but mishears names and fast speech more
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_CLAUDE_MODEL = "claude-haiku-5-5"  # fast + cheap; use "claude-sonnet-5-5" for higher quality

# =============================================================================
# Gemini call + parsing
# =============================================================================
_client = None


def _get_client():
    global _client
    if _client is None:
        from google import genai

        key = os.getenv("GEMINI_API_KEY", "").strip()
        if not key:
            raise RuntimeError(
                "GEMINI_API_KEY is missing. Copy .env.example to .env and paste your key in it."
            )
        _client = genai.Client(api_key=key)
    return _client


def build_user_message(transcript, target, previous_prompt="", note=""):
    parts = [f"Requested target: {target}", f"Original transcript:\n{transcript.strip()}"]
    if previous_prompt.strip():
        parts.append(f"Previous prompt (the user is not fully happy with it):\n{previous_prompt.strip()}")
    if note.strip():
        parts.append(f"User's correction note:\n{note.strip()}")
    elif previous_prompt.strip():
        parts.append("User's correction note:\n(none - just produce a better alternative)")
    return "\n\n".join(parts)


def parse_response(text):
    """Return (target, prompt, feedback). Tolerant of markdown fences / extra whitespace."""
    text = text.strip()
    t = re.search(r"^\W*TARGET:\s*(.+)$", text, re.M | re.I)
    p = re.search(r"^\W*PROMPT:\s*\n?", text, re.M | re.I)
    # keep the LAST "FEEDBACK:" line, so a prompt that mentions the word is safe
    f = None
    for f in re.finditer(r"^\W*FEEDBACK:[ \t]*(.*)$", text, re.M | re.I):
        pass
    if not p:
        return (t.group(1).strip() if t else "Unknown"), text, ""
    start = p.end()
    end = f.start() if f and f.start() >= start else len(text)
    prompt = text[start:end].strip()
    prompt = re.sub(r"^```\w*\n|\n```$", "", prompt).strip()
    feedback = f.group(1).strip() if f and f.start() >= start else ""
    return (t.group(1).strip() if t else "Unknown"), prompt, feedback


def _provider():
    """PROVIDER in .env wins; otherwise Claude if an Anthropic key exists, else Gemini."""
    p = os.getenv("PROVIDER", "").strip().lower()
    if p in ("claude", "gemini"):
        return p
    return "claude" if os.getenv("ANTHROPIC_API_KEY", "").strip() else "gemini"


def _system():
    if not VOCAB:
        return SYSTEM_PROMPT
    return (
        SYSTEM_PROMPT
        + "\nKNOWN TERMS: the transcript is speech-to-text and may have misheard these names/terms. "
        + "If a word sounds like one of them, use the correct spelling: "
        + ", ".join(VOCAB)
        + "\n"
    )


def _stream_claude(user_message):
    """Yield text chunks as Claude writes them."""
    import anthropic

    key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY is missing. Put it in your .env file.")
    model = os.getenv("CLAUDE_MODEL", "").strip() or DEFAULT_CLAUDE_MODEL
    with anthropic.Anthropic(api_key=key).messages.stream(
        model=model,
        max_tokens=2000,
        system=_system(),
        messages=[{"role": "user", "content": user_message}],
    ) as stream:
        yield from stream.text_stream


def _stream_gemini(user_message):
    from google.genai import types

    model = os.getenv("GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL
    for chunk in _get_client().models.generate_content_stream(
        model=model,
        contents=user_message,
        config=types.GenerateContentConfig(system_instruction=_system()),
    ):
        if chunk.text:
            yield chunk.text


def rewrite_stream(transcript, target="Auto", previous_prompt="", note=""):
    """Yield (target, prompt, feedback) repeatedly as the answer streams in."""
    msg = build_user_message(transcript, target, previous_prompt, note)
    chunks = _stream_claude(msg) if _provider() == "claude" else _stream_gemini(msg)
    text = ""
    for c in chunks:
        text += c
        yield parse_response(text)
    if not text.strip():
        raise RuntimeError("The model returned an empty response. Try again.")


def rewrite(transcript, target="Auto", previous_prompt="", note=""):
    """Non-streaming convenience wrapper. Returns the final (target, prompt, feedback)."""
    result = None
    for result in rewrite_stream(transcript, target, previous_prompt, note):
        pass
    if result is None:
        raise RuntimeError("The model returned an empty response. Try again.")
    return result


# =============================================================================
# Speech to text (local, offline after first model download)
# =============================================================================
_whisper = None


def load_whisper():
    global _whisper
    if _whisper is None:
        from faster_whisper import WhisperModel

        _whisper = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
    return _whisper


def transcribe(audio_path):
    segments, _ = load_whisper().transcribe(
        audio_path,
        language="en",
        beam_size=1,  # greedy decoding: much faster than beam search, tiny accuracy cost
        vad_filter=True,
        condition_on_previous_text=False,
        initial_prompt=("Terms: " + ", ".join(VOCAB) + ".") if VOCAB else None,
        hotwords=", ".join(VOCAB) if VOCAB else None,
    )
    return " ".join(s.text.strip() for s in segments).strip()


# =============================================================================
# UI (Gradio)
# =============================================================================
def build_ui():
    import gradio as gr

    def on_audio(audio_path):
        if not audio_path:
            return gr.update()
        t0 = time.time()
        try:
            text = transcribe(audio_path)
        except Exception as e:  # noqa: BLE001
            raise gr.Error(f"Transcription failed: {e}")
        print(f"[timing] transcription: {time.time() - t0:.1f}s")
        if not text:
            raise gr.Error("I couldn't hear any speech. Try recording again.")
        return text

    def run(transcript, target, previous_prompt="", note=""):
        if not (transcript or "").strip():
            raise gr.Error("Nothing to rewrite - record something or type in the text box first.")
        t0 = time.time()
        try:
            for tgt, prompt, feedback in rewrite_stream(transcript, target, previous_prompt, note):
                # text appears as it is written instead of after a long wait
                yield f"**Target detected:** {tgt}", prompt, f"**Feedback:** {feedback}" if feedback else "", ""
        except Exception as e:  # noqa: BLE001
            raise gr.Error(str(e))
        print(f"[timing] rewrite: {time.time() - t0:.1f}s")

    def first_run(transcript, target):
        yield from run(transcript, target)

    def redo(transcript, target, previous_prompt, note):
        yield from run(transcript, target, previous_prompt, note)

    with gr.Blocks(title="Prompt Translator") as demo:
        gr.Markdown("# Prompt Translator\nSpeak or type your messy thought. Review the result, then copy it yourself. Nothing is sent anywhere.")
        with gr.Row():
            with gr.Column():
                mic = gr.Audio(sources=["microphone"], type="filepath", label="Record (click the mic, then Stop)")
                transcript = gr.Textbox(
                    label="Transcript (editable - fix any misheard words, or just type here)",
                    lines=6,
                    placeholder="Your words appear here after recording. You can also type directly.",
                )
                target = gr.Radio(TARGET_CHOICES, value="Auto", label="Target")
                go = gr.Button("Translate to prompt", variant="primary")
            with gr.Column():
                detected = gr.Markdown()
                out = gr.Textbox(label="Your prompt", lines=14, interactive=True, buttons=["copy"])
                feedback = gr.Markdown()
                note = gr.Textbox(
                    label="Edit / redo note (optional)",
                    placeholder='e.g. "make it shorter" or "you missed that it is for my CS class"',
                )
                redo_btn = gr.Button("Redo with note")

        mic.change(on_audio, mic, transcript)
        go.click(first_run, [transcript, target], [detected, out, feedback, note])
        redo_btn.click(redo, [transcript, target, out, note], [detected, out, feedback, note])
    return demo


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit("Use test_app.py for tests.")
    # Load the speech model now, in the background, so your first recording isn't slow.
    threading.Thread(target=load_whisper, daemon=True).start()
    build_ui().launch(inbrowser=True)
