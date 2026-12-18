# Prompt Translator

A small personal tool for people who think out loud. Talk (or type) a messy, rambling thought and get back a clean, strong prompt to paste into Claude, ChatGPT, Gemini, or Claude Code. You always review it first: **nothing is ever sent anywhere automatically, and it never presses Enter for you.**

- Speech-to-text runs **locally** with [faster-whisper](https://github.com/SYSTRAN/faster-whisper). Only the resulting text goes to the LLM.
- The rewrite uses the **Claude API** (recommended) or the **Gemini API**.
- It picks the right prompt style: a chat-AI prompt (context, ask, constraints, format) or a coding-agent prompt (goal, requirements, tech details, and a plan-first request only when the task warrants it), then adds one line of feedback on what was vague in how you said it.

Windows 11 only for the hotkey version. The browser version should work anywhere Python runs.

## Two ways to use it

| | Hotkey version (`hotkey_app.py`) | Browser version (`app.py`) |
|---|---|---|
| How | Press **Ctrl+Shift+Space**, talk, press it again | Open a local page, click Record / Stop |
| Output | Pasted into whatever text box has focus | Shown on the page with a copy button |
| Extras | On-screen status badge, beeps, hotkey to switch target | Editable transcript, target picker, "Redo with note" box |

## One-time setup (Windows 11, PowerShell)

1. **Put the folder somewhere with a short path**, e.g. `C:\prompt-translator`. Very long paths break Python virtual environments on Windows.

2. **Open PowerShell in the folder.** In File Explorer, open the folder, click the address bar, type `powershell`, press Enter.

3. **Create the environment and install.** Use Python 3.12 or 3.13 (3.13 is what this was tested on):

   ```powershell
   py -3.13 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

   - If `Activate.ps1` is blocked ("running scripts is disabled"), run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once and retry.
   - If `py -3.13` says no such version, install Python from python.org (tick "Add to PATH") or use a version you have.

4. **Get an API key** (either one; Claude is used if both are set):
   - **Claude:** https://console.anthropic.com/settings/keys, then Create Key. A rewrite costs a fraction of a cent.
   - **Gemini (free tier):** https://aistudio.google.com/apikey, then Create API key.

5. **Put the key in `.env`:**

   ```powershell
   copy .env.example .env
   notepad .env
   ```

   Paste the key after `ANTHROPIC_API_KEY=` (or `GEMINI_API_KEY=`) with no spaces or quotes. Save and close.
   **Only ever put your key in `.env`.** It is git-ignored. Never put it in `.env.example`.

## Using it every day

### Hotkey version

Double-click **`run_hotkey.bat`** (or activate the venv and run `python hotkey_app.py`). Wait for "Ready", then leave the window open or minimized.

1. Click into the box you want the prompt in.
2. Press **Ctrl+Shift+Space** (high beep) and talk. A badge at the bottom of the screen shows **Recording**.
3. Press **Ctrl+Shift+Space** again (lower beep, badge shows **Thinking**). After a few seconds a higher beep and a green **Pasted** badge mean the prompt was pasted.
4. Read it, edit it, and press Enter yourself.

**Changing the target:** press **Ctrl+Alt+Space** to cycle **Auto → Chat AI → Coding Agent**. The badge shows the current choice, and it is shown again while recording. Use *Coding Agent* when you are writing for Claude Code or similar, *Chat AI* for normal chat, and *Auto* to let it guess. The badge never takes keyboard focus, so pasting still goes where you were typing.

**Settings:** press **Ctrl+Alt+S** for a small settings window where you choose the badge position (any corner or top/bottom center), turn the badge off, or turn beeps off. Choices are saved to `settings.json` (git-ignored).

To quit, click the black window and press Ctrl+C.

You can switch windows or monitors while recording. After you stop, stay on the target window until the final beep, because the paste goes to whichever window has focus. It cannot paste into windows running as administrator.

### Browser version

Double-click **`run.bat`**. A page opens at http://127.0.0.1:7860. Click the mic, talk, Stop, fix any misheard words, pick Auto / Chat AI / Coding Agent, and click **Translate to prompt**. Type "make it shorter" (etc.) and click **Redo with note** to regenerate.

## Customizing

- **How prompts are written:** edit `SYSTEM_PROMPT` at the top of `app.py`.
- **Words the speech model mishears** (names, jargon): add them to `my_words.txt`, one per line, then restart. Only add words that fail repeatedly.
- **More accurate transcription:** set `WHISPER_MODEL = "small.en"` in `app.py` (slower, larger download).
- **Badge position, badge on/off, beeps on/off:** Ctrl+Alt+S in the running app (see above).
- **Hotkey keys:** `HOTKEY`, `TARGET_HOTKEY`, `SETTINGS_HOTKEY` at the top of `hotkey_app.py`.
- **Models:** `CLAUDE_MODEL` / `GEMINI_MODEL` in `.env`. Default is `claude-haiku-5-5` for speed; `claude-sonnet-5-5` is higher quality.
- **Tests** (no mic or key needed): `python test_app.py`

## Troubleshooting

- `API_KEY is missing`: `.env` not created, or saved as `.env.txt`.
- Slow first recording: the speech model (~150 MB) downloads and loads once.
- No beeps: check Windows is sending sound to your current output device.
- Hotkey does nothing: some security tools block global key listeners; change `HOTKEY` if another app uses it.
- Quota / 429 error: you hit an API rate limit; wait a minute.
- Model not found: update the model name in `.env` to a current one.
- `unexpected keyword argument 'metadata_errors'`: you have a too-new `av` package. `requirements.txt` pins a compatible one.

## Privacy

Audio never leaves your machine. The transcript text is sent to whichever API you configure. Your key lives only in your local `.env`.
