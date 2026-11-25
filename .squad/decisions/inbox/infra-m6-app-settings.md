### 2026-11-25: M6 app settings set by Terraform; App Insights hidden-link tag ignored
**By:** Infra (approved by Rob McKenna)
**What:**
- `infra/app.tf` now sets the 28 §8 settings the web app was running on code defaults: `VOICE_TOKEN_SCOPE`,
  `ATTEMPT_RETENTION_DAYS`, `REHEARSAL_MAX_SESSION_S`, `REHEARSAL_RESUME_GRACE_S`, the 14 `LIVE_*`, the 6 `WS_*`
  (`WS_MAX_FRAME_BYTES`, `WS_MAX_FRAMES_PER_S`, `WS_FRAME_BURST`, `WS_MAX_BYTES_PER_S`, `WS_HEARTBEAT_S`,
  `WS_ALLOWED_ORIGINS`), `LOW_RETRIEVAL_FLOOR_SEARCH`, `LOW_RETRIEVAL_FLOOR_PGVECTOR`, `COACHING_FIGURE_POLICY` and
  `CSP_REPORT_ONLY`. Values equal §8 and the `app/config.py` defaults, so app behaviour is unchanged.
- `WS_ALLOWED_ORIGINS = "https://${local.names.app}.azurewebsites.net"`, derived from the app name local (the web
  app's `default_hostname` cannot be referenced in its own `app_settings`: self-reference). The app already allows
  its own host through `WEBSITE_HOSTNAME`, so this only makes the allow-list explicit. It differs from the §8
  default `""` (Rob asked for the hostname-derived value).
- The web app has `lifecycle { ignore_changes = [tags["hidden-link: /app-insights-resource-id"]] }`, so the
  portal-added App Insights link tag is no longer planned for removal (map index notation:
  https://developer.hashicorp.com/terraform/language/meta-arguments/lifecycle#ignore_changes).
**Why:** §9.2 requires "all §8 env vars set"; the M6 pre-deploy check found these missing. The tag was the only drift.
**Plan (refreshed, Postgres Ready):** 0 to add, 1 to change (`azurerm_linux_web_app.main`, 28 app settings added,
tag kept), 0 to destroy. Saved outside the repo; not applied.
**Not changed:** names, SKUs, network posture, other resources, §9 variable/output names. Applying restarts the
web app (in-place app settings update) and needs Rob's approval of the saved plan.
