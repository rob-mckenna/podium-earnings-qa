### 2026-11-25: PR #101 revision by Tester (Frontend locked out)
**By:** Tester (requested by Rob McKenna)
**What:**
- Lead B1 / Rai F1: the blocked/unavailable microphone message names the button that works in the current status: **Start** while the session is `created` (Start asks again), **Use microphone** once it is running. The toggle stays disabled before `running` (simpler than enabling it, and Start already asks for the microphone). Lab Module 7 matches; a static test pins strings, status mapping and the enabled buttons.
- Rai F2: the console (Microphone group and the Source hint) and the lab say audio is sent for transcription and not recorded, and the transcript text is saved with the session. Checked against `app/live/api.py` / `mic.py` (audio forwarded and dropped, never stored) and `session.py` (transcript events stored in `live_event`).
- Rai F3: hint "Let everyone on the call know it is being transcribed." and a lab step before Start.
- Lead N1: PR checklist corrected; a reload releases the audio socket (`pagehide` → 1000) and **Use microphone** opens a fresh one (1008 "refused" if the server still holds the old one). 1013 is only the resume after a guard close.
**Why:** Reviewer Rejection Protocol on #101. No back-end, §7, CSP or `data/` change; 1009 behaviour unchanged.
