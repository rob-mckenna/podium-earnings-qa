# Infra: REST gpt-transcribe + realtime split

Rob approved option (ii). New deployment gpt-transcribe (2026-07-28, GlobalStandard) backs TRANSCRIBE_DEPLOYMENT (REST /audio/transcriptions). gpt-realtime-whisper kept as realtime_transcribe_model / REALTIME_TRANSCRIBE_DEPLOYMENT for M5. Existing state address renamed with one-time local `terraform state mv` (moved block impossible). New §9 names added.
