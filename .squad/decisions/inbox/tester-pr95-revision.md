### 2026-11-24: PR #95 revision by Tester (Frontend locked out)
**By:** Tester (requested by Rob McKenna)
**What:**
- Lead's B1 fix: the transcript auto-scrolls only its own list and only when it was already at the bottom. It never moves the page.
- Rob runs B2 (the iPad 1024×768 / 768×1024 checklist and screenshots) himself. No Playwright.
- The Executive link path lives in one place, `EXEC_LINK_PREFIX` in `live-common.js`. A test pins it to the server's `_urls()["exec_link"]`, because only POST `/api/live/sessions` returns the link.
- Loading a block on the iPad retries at most twice (2 s, 4 s, with jitter; guardrail 19), then shows "Ask IR to show it again."
- At 1100 px or narrower, reminders sit in the left column under the transcript.
- Rai F1–F4 and F6–F8 are applied. For F5, only the live region was added; Rob declined the "previous answer" line, so the iPad text stays as it was.
**Why:** Reviewer Rejection Protocol on #95; Rob's decisions on 2026-11-24. No back-end or contract changes.
