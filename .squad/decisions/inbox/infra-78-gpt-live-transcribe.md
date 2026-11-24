### 2026-11-24: #78 gpt-live-transcribe comparison deployment (applied)

**By:** Infra (requested by Rob McKenna)

#### Decision (proposed, not applied)
- New, additive names (no §9 name renamed): variable `realtime_transcribe_alt_model`
  (default `{ gpt-live-transcribe, 2026-07-28, GlobalStandard, 1 }`, `null` = not deployed), resource
  `azurerm_cognitive_deployment.realtime_transcribe_alt` (count, last in the sequential `depends_on` chain after
  `gpt_live`), app setting `REALTIME_TRANSCRIBE_DEPLOYMENT_ALT` (empty when null), output
  `realtime_transcribe_alt_deployment`. Added to §8, §9.2, §9.3, §9.4 and `infra/README.md`; preflight warns (not
  fails) when the region lacks the model.
- Version `2026-07-28`: the Foundry account's model list (`az cognitiveservices account list-models`) and the Learn
  region table list `2026-07-28`; the Learn realtime how-to pages say `2026-07-29`. The account catalogue wins.
- Quota: `OpenAI.GlobalStandard.gpt-live-transcribe` in westus3 is 0 used of 10; capacity 1 fits.
- Branch is based on `squad/m6-infra` (#77, fast-forward), so the plan keeps the live
  `--ws-max-size 1048576 --ws-per-message-deflate false` command line.
- No app code reads `REALTIME_TRANSCRIBE_DEPLOYMENT_ALT` yet (the comparison comes after S4).

#### Plan
`1 to add, 1 to change, 0 to destroy`. The add is the deployment; the change is the web app in place, only
`app_settings` (+`REALTIME_TRANSCRIBE_DEPLOYMENT_ALT`). The saved plan used `-refresh=false` because PostgreSQL was
Stopped (nightly governance) and refreshing its Entra admin fails. A refreshed plan run just before computed the same
diff. Before apply: start PostgreSQL and re-plan with refresh.

#### Applied (Rob approved a80=replan_apply and docs80, 2026-11-24)
- PostgreSQL was started and the plan was re-run with refresh: `1 to add, 1 to change, 0 to destroy`. The only web app
  diff was `app_settings` +`REALTIME_TRANSCRIBE_DEPLOYMENT_ALT`, and the command line was unchanged.
- `Apply complete! Resources: 1 added, 1 changed, 0 destroyed.` The deployment `gpt-live-transcribe` is Succeeded and
  the app setting is present. The site restarted (startup probe passed); `/healthz` returns 401 through Easy Auth.
- The state was copied back to the main checkout (the earlier state is kept as `terraform.tfstate.pre-m78.backup`).
  PostgreSQL was left running for the #76 eval.
