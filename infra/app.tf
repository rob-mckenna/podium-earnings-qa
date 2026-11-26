locals {
  app_settings = {
    AZURE_TENANT_ID = local.tenant_id

    FOUNDRY_ACCOUNT_ENDPOINT = "https://${local.names.foundry}.cognitiveservices.azure.com/"
    AZURE_OPENAI_ENDPOINT    = "https://${local.names.foundry}.openai.azure.com/openai/v1/"
    FOUNDRY_PROJECT_ENDPOINT = "https://${local.names.foundry}.services.ai.azure.com/api/projects/${azurerm_cognitive_account_project.podium.name}"

    CHAT_DEPLOYMENT                    = local.chat_deployment
    EMBEDDING_DEPLOYMENT               = local.embedding_deployment
    EMBEDDING_DIMENSIONS               = tostring(var.embedding_model.dimensions)
    VOICE_DEPLOYMENT                   = local.voice_deployment
    TRANSCRIBE_DEPLOYMENT              = local.transcribe_deployment
    REALTIME_TRANSCRIBE_DEPLOYMENT     = local.realtime_transcribe_deployment
    REALTIME_TRANSCRIBE_DEPLOYMENT_ALT = local.realtime_transcribe_alt_deployment
    GPT_LIVE_DEPLOYMENT                = var.enable_gpt_live ? local.gpt_live_deployment : ""
    VOICE_PROVIDER                     = "realtime"
    VOICE_TOKEN_SCOPE                  = "https://cognitiveservices.azure.com/.default"

    REHEARSAL_MAX_SESSION_S  = "1800"
    REHEARSAL_RESUME_GRACE_S = "60"
    ATTEMPT_RETENTION_DAYS   = "90"

    # Live call assist (M6), SQUAD_BOOTSTRAP.md section 8 values.
    LIVE_QUESTION_END_SILENCE_MS = "700"
    LIVE_PARTIAL_MIN_INTERVAL_MS = "250"
    LIVE_MAX_SESSION_S           = "7200"
    LIVE_MAX_VIEWERS             = "10"
    LIVE_IR_RESERVED_VIEWERS     = "2"
    LIVE_MAX_SOCKETS_PER_USER    = "3"
    LIVE_SELECT_MAX_PER_S        = "5"
    LIVE_VIEWERS_COALESCE_MS     = "1000"
    LIVE_MIC_COMMIT_SILENCE_MS   = "700"
    LIVE_MIC_FORCE_COMMIT_MS     = "3000"
    LIVE_WS_MAX_FRAME_BYTES      = "4096"
    LIVE_WS_MAX_FRAMES_PER_S     = "10"
    LIVE_AUDIO_MAX_FRAME_BYTES   = "65536"
    LIVE_AUDIO_MAX_FRAMES_PER_S  = "50"
    LIVE_SPECULATIVE_PART0       = "false"

    # Shared WebSocket guard. WS_MAX_FRAME_BYTES matches uvicorn's --ws-max-size in app_command_line.
    WS_MAX_FRAME_BYTES  = "1048576"
    WS_MAX_FRAMES_PER_S = "50"
    WS_FRAME_BURST      = "100"
    WS_MAX_BYTES_PER_S  = "524288"
    WS_HEARTBEAT_S      = "20"
    # The app's own host is always allowed (WEBSITE_HOSTNAME); listing it keeps the allow-list explicit.
    WS_ALLOWED_ORIGINS = "https://${local.names.app}.azurewebsites.net"

    SPEECH_DIARIZATION_ENABLED = tostring(var.enable_speech_diarization)
    SPEECH_RESOURCE_ID         = var.enable_speech_diarization ? azurerm_cognitive_account.foundry.id : ""

    SEARCH_ENDPOINT    = "https://${local.names.search}.search.windows.net"
    SEARCH_INDEX       = "podium-collateral"
    SEARCH_SYNONYM_MAP = "podium-synonyms"

    PGHOST     = azurerm_postgresql_flexible_server.main.fqdn
    PGDATABASE = "podium"
    PGUSER     = local.names.app
    PGPORT     = "5432"
    PGSSLMODE  = "require"

    RETRIEVER                  = "search"
    MATCH_CONFIDENCE_THRESHOLD = "0.70"
    CANDIDATE_TOP_K            = "5"
    # reasoning_effort on the candidate pick call only (M6, Rob); the splitter sends none.
    # Empty sends nothing; low is suspended: 7-run check, E-114 confident wrong 4/7 with low, 0/7 unset.
    PICK_REASONING_EFFORT = ""
    # E-116 (exception to #76 R2b; pending Rob's 8 approval): search a topic-less first part with the
    # topic of the preamble the splitter dropped. Search only; part text unchanged. "false" = R2b.
    TOPIC_CARRY_PART0 = "true"
    # D3 low-retrieval-support floors (label only; never change confidence or abstain).
    LOW_RETRIEVAL_FLOOR_SEARCH   = "0.50"
    LOW_RETRIEVAL_FLOOR_PGVECTOR = "0.60"
    COACHING_FIGURE_POLICY       = "approved_only"

    COLLATERAL_PDF    = "data/focus_questions.pdf"
    INGEST_ON_STARTUP = "false"
    PAGE_IMAGE_DPI    = "110"

    AUTH_MODE       = "easyauth"
    MOCK_AZURE      = "false"
    CSP_REPORT_ONLY = "false"

    # Local auth is off on Application Insights: the exporter must send with the system-assigned identity.
    APPLICATIONINSIGHTS_CONNECTION_STRING     = azurerm_application_insights.main.connection_string
    APPLICATIONINSIGHTS_AUTHENTICATION_STRING = "Authorization=AAD"
    OTEL_SERVICE_NAME                         = "podium"
    # Statsbeat (the exporter's own usage telemetry) posts to a fixed public endpoint outside the AMPLS,
    # which fails DNS under PrivateOnly ingestion. App telemetry is unaffected.
    APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL = "true"

    # The build-time pip install reads PIP_INDEX_URL, so it always points at the approved index.
    SCM_DO_BUILD_DURING_DEPLOYMENT = "true"
    PIP_INDEX_URL                  = var.pip_index_url
    WEBSITES_PORT                  = "8000"
  }
}

resource "azurerm_service_plan" "main" {
  name                = local.names.plan
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  os_type             = "Linux"
  sku_name            = var.app_service_sku
  tags                = local.tags
}

resource "azurerm_linux_web_app" "main" {
  name                = local.names.app
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  service_plan_id     = azurerm_service_plan.main.id
  tags                = local.tags

  https_only                                     = true
  public_network_access_enabled                  = true
  virtual_network_subnet_id                      = local.subnet_app_id
  ftp_publish_basic_authentication_enabled       = false
  webdeploy_publish_basic_authentication_enabled = false

  app_settings = local.app_settings

  identity {
    type = "SystemAssigned"
  }

  site_config {
    # B1 does not support always_on, and subscription governance resets it nightly (first request after idle is slow).
    always_on              = false
    websockets_enabled     = true
    ftps_state             = "Disabled"
    http2_enabled          = true
    minimum_tls_version    = "1.2"
    vnet_route_all_enabled = var.route_all_outbound_through_vnet
    # #37 S3: uvicorn bounds each WebSocket message before the app reads it (default 16 MiB after inflate).
    # 1 MiB = WS_MAX_FRAME_BYTES, so every smaller app cap still closes with the app's own code; no
    # permessage-deflate, so the cap is wire bytes and there is no decompression amplification.
    app_command_line = "uvicorn app.main:app --host 0.0.0.0 --port 8000 --ws-max-size 1048576 --ws-per-message-deflate false"

    ip_restriction_default_action = length(var.allowed_ip_cidrs) > 0 ? "Deny" : "Allow"

    dynamic "ip_restriction" {
      for_each = { for i, cidr in var.allowed_ip_cidrs : "allow-${i}" => { cidr = cidr, priority = 100 + i } }
      content {
        name       = ip_restriction.key
        action     = "Allow"
        ip_address = ip_restriction.value.cidr
        priority   = ip_restriction.value.priority
      }
    }

    application_stack {
      python_version = var.python_version
    }
  }

  # Easy Auth v2, Microsoft Entra ID, no client secret anywhere: without a secret App Service uses the
  # ID-token (implicit) flow. The app registration must have ID-token issuance enabled (HANDS_ON_LAB.md Module 1).
  auth_settings_v2 {
    auth_enabled           = true
    require_authentication = true
    unauthenticated_action = "RedirectToLoginPage"
    default_provider       = "azureactivedirectory"
    require_https          = true
    runtime_version        = "~1"

    active_directory_v2 {
      client_id            = var.entra_auth_client_id
      tenant_auth_endpoint = "https://login.microsoftonline.com/${local.tenant_id}/v2.0/"
    }

    login {
      token_store_enabled = true
    }
  }

  lifecycle {
    # Added by the portal when Application Insights is linked; not managed here.
    ignore_changes = [tags["hidden-link: /app-insights-resource-id"]]
  }
}
