### 2026-11-27: #126 realtime_transcribe_alt_model defaults to null (proposed, plan pending)

**By:** Infra (requested by Rob McKenna)

- Default of `realtime_transcribe_alt_model` changes from `{ gpt-live-transcribe, 2026-07-28, GlobalStandard, 1 }`
  to `null` until #78 is decided. No §9 variable, output, resource or app-setting name changes; SKU unchanged.
- `REALTIME_TRANSCRIBE_DEPLOYMENT_ALT` stays in `app_settings` and becomes `""`. No app code reads it
  (`app/config.py` has no field; `extra="ignore"`), so startup, live mode (`REALTIME_TRANSCRIBE_DEPLOYMENT`) and
  `MOCK_AZURE=true` are unaffected.
- Expected plan (the demo `terraform.tfvars` does not set the variable): **destroy**
  `azurerm_cognitive_deployment.realtime_transcribe_alt[0]` and update in place the web app `app_settings`
  (`REALTIME_TRANSCRIBE_DEPLOYMENT_ALT` → `""`). The destroy needs Rob's approval (guardrail 15); plan/apply wait
  until after the #79 soak. To keep the deployment, set `realtime_transcribe_alt_model` explicitly in tfvars.
- Source: azurerm 5.14.0 `azurerm_cognitive_deployment` docs (terraform MCP); the existing `count` pattern is unchanged.
