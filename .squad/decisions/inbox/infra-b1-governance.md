# Infra — Accept B1 / always_on=false (governance resets nightly)

**Date:** 2026-11-22 · **Branch:** `squad/infra-b1-governance` · **Approved by:** Rob McKenna

## Deviation from SQUAD_BOOTSTRAP §9
`app_service_sku` default changes `B2` -> `B1` and the web app's `always_on` changes `true` -> `false` (B1 does not support it).
Variable and output names are unchanged.

## Why
A nightly governance job in the demo subscription stops PostgreSQL (~05:05 UTC) and resets the App Service plan to B1
(~05:37 UTC), each day in the Activity Log. Terraform's desired state now matches what the platform enforces.

## Consequences
First request after idle is slow. PostgreSQL must be started before a demo. `SQUAD_BOOTSTRAP.md` §9, `infra/README.md` and
`HANDS_ON_LAB.md` are updated. The saved plan is posted in the PR and is not applied by this PR.
