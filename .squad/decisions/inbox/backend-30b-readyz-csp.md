### 2026-11-23: #30 NB1/NB5 - /readyz restricted to Admin/IR; security headers + CSP
**By:** Backend (approved by Rob McKenna)
- `/readyz` requires role Admin or IR (`require_roles`); `/healthz` stays unauthenticated at the app layer. No App
  Service health check or script calls `/readyz` (infra has no `health_check_path`).
- Every HTTP response carries CSP, `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy`,
  `Cross-Origin-Opener-Policy` and HSTS (always sent; browsers ignore it over http). `CSP_REPORT_ONLY=true` switches
  the CSP to report-only for Azure smoke tests.
- CSP deviation from the approved set: `img-src 'self' data:` for the `data:,` placeholder favicon in three pages.
  `connect-src 'self' wss://<request host>` (host validated as hostname[:port], else `'self'` only).
