# Sankalp — the plan we work from

Read this before any change. If a change is not in this file, ask first; do not add features
nobody asked for.

## Where we are (28 Dec 2026)

- The core tools are ON for the model: calculator, festival calendar and web research.
- Plugin tools are OFF for the model. No plugin declaration goes to Gemini — not one letter.
- The app keeps the plugin section: a person connects Gmail / Zoho / GitHub with their own key and
  our server fetches the data directly. No model call, no tokens, no cost.
- Web chat UI is done (black & white, answer card, waveform voice input, camera, + popover).
- Android is on 2.1.29 with the backend URL fixed and the APK release publishing from main.

## The order of work

1. Chat answer quality first: history window (20 messages), instruction, speed, honest errors.
2. Tools/MCP later — only after a plan is written and a startup credit is approved.
3. Every tool added ONE AT A TIME, tested, then the next. Never five in one push.

## Rules we do not break

- The model chooses the tool. No keyword routing, ever.
- A bug found is fixed at its cause, not patched with a prompt.
- Check the blast radius: the file, what it calls, what calls it.
- Never report done before CI is green.
- Ask before pushing when the work was only a check.
