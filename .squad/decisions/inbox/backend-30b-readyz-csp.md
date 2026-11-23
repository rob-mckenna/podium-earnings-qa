### 2026-11-23: #30 NB1/NB5 - /readyz restricted to Admin/IR; security headers + CSP
**By:** Backend (approved by Rob McKenna)
- `/readyz` requires role Admin or IR (`require_roles`); `/healthz` stays unauthenticated at the app layer. No App
  Service health check or script calls `/readyz` (infra has no `health_check_path`).
- Every HTTP response carries CSP, `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy`,
  `Cross-Origin-Opener-Policy` and HSTS (always sent; browsers ignore it over http). `CSP_REPORT_ONLY=true` switches
  the CSP to report-only for Azure smoke tests.
- CSP and headers match the set Rob approved exactly (no deviations): `img-src 'self'` (the `data:,` favicons were
  replaced by a same-origin `/static/favicon.svg`), HSTS `max-age=31536000` without `includeSubDomains`, and
  `connect-src 'self' wss://<host>`, where the host is `WEBSITE_HOSTNAME` when App Service sets it, else the request
  Host; either must fully match hostname[:port], else `'self'` only. Unhandled 500s carry the same headers.
- Revised by Frontend after the Lead review (reviewer lockout on Backend).
