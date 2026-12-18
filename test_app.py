"""Offline tests: parser, edit/redo message building, UI construction. No API key or mic needed."""
import types
import app

MESSY = ("um so like I need a thing for my CS class, uh, a python script that, you know, "
         "reads a csv and makes a bar chart, and it should be simple, no fancy libraries")

GOOD = """TARGET: Coding Agent - asks for a Python script
PROMPT:
Goal: Write a Python script for my CS class.
Requirements: read a CSV, draw a bar chart. Keep it simple.
FEEDBACK: You didn't say which columns to plot or the CSV layout."""

FENCED = "TARGET: Chat AI - advice\nPROMPT:\n```\nHelp me plan.\nFEEDBACK: inside prompt text\n```\nFEEDBACK: Say your deadline."


def test_parse():
    t, p, f = app.parse_response(GOOD)
    assert t.startswith("Coding Agent") and p.startswith("Goal:") and "columns" in f
    t, p, f = app.parse_response(FENCED)
    assert t.startswith("Chat AI") and f == "Say your deadline.", (t, p, f)
    assert p == "Help me plan.\nFEEDBACK: inside prompt text", p
    t, p, f = app.parse_response("just some text")
    assert p == "just some text" and f == ""


def test_messages():
    m = app.build_user_message(MESSY, "Auto")
    assert "Requested target: Auto" in m and "Previous prompt" not in m
    m = app.build_user_message(MESSY, "Chat AI", "old prompt", "make it shorter")
    assert "old prompt" in m and "make it shorter" in m and "Chat AI" in m


def test_redo_loop_with_fake_gemini():
    import os
    calls = []
    app._stream_claude = lambda m: (calls.append(m), iter([GOOD[:40], GOOD[40:]]))[1]
    os.environ["PROVIDER"] = "claude"
    r1 = app.rewrite(MESSY, "Auto")
    r2 = app.rewrite(MESSY, "Auto", r1[1], "make it shorter")
    assert len(calls) == 2 and "make it shorter" in calls[1] and r1[1] in calls[1]
    # provider selection
    os.environ["PROVIDER"] = ""
    os.environ["ANTHROPIC_API_KEY"] = "x"
    assert app._provider() == "claude"
    os.environ["ANTHROPIC_API_KEY"] = ""
    assert app._provider() == "gemini"


def test_ui_builds():
    assert app.build_ui() is not None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)

