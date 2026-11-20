### 2026-11-20: M2 — keyless + private monitoring (AMPLS) implemented
**By:** Infra
**What:**
- Log Analytics and Application Insights: local auth off, public ingestion and query off (azurerm 5.14.0 names:
  LAW `local_authentication_enabled` / `internet_ingestion_access_type` / `internet_query_access_type`; App
  Insights `local_authentication_enabled` / `internet_ingestion_enabled` / `internet_query_enabled`).
- AMPLS `<base>-ampls` (ingestion and query `PrivateOnly`), both resources scoped, private endpoint
  `<base>-pe-monitor` (`azuremonitor`) in `snet-private-endpoints`, five Azure Monitor private DNS zones linked to
  the VNet. `existing_private_dns_zone_ids` gains keys `monitor`, `oms`, `ods`, `agentsvc`, `blob` (variable name
  unchanged).
- App identity → `Monitoring Metrics Publisher` on App Insights; app setting
  `APPLICATIONINSIGHTS_AUTHENTICATION_STRING = Authorization=AAD`.
- No route-all change, no NAT gateway, no `WEBSITE_DNS_SERVER`: VNet-integrated apps use the VNet DNS and its
  linked private zones, and private-endpoint IPs are RFC1918, so they route through VNet integration with
  route-all off.
**Why:** Rob's M2 plan review decision (keyless + private monitoring, guardrail 7).
**Open for Rob:** query is private-only, so portal Logs / Transaction search (HANDS_ON_LAB evaluation step) only
work from a client connected to the VNet. Alternative: `query_access_mode = "Open"` + public query enabled while
ingestion stays private. M3 must wire `azure-monitor-opentelemetry` with `DefaultAzureCredential`.
