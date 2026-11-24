# Foundry resource (kind AIServices, project management enabled) + Foundry project. No hubs, no storage.
resource "azurerm_cognitive_account" "foundry" {
  name                = local.names.foundry
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  kind                = "AIServices"
  sku_name            = "S0"
  tags                = local.tags

  project_management_enabled    = true
  custom_subdomain_name         = local.names.foundry
  public_network_access_enabled = false
  local_auth_enabled            = false

  identity {
    type = "SystemAssigned"
  }

  network_acls {
    default_action = "Deny"
  }
}

resource "azurerm_cognitive_account_project" "podium" {
  name                 = local.names.project
  cognitive_account_id = azurerm_cognitive_account.foundry.id
  location             = azurerm_resource_group.main.location
  display_name         = "Podium earnings Q&A"
  description          = "Evaluation runs and tracing for Podium (synthetic data only)."
  tags                 = local.tags

  identity {
    type = "SystemAssigned"
  }
}

# Model deployments are written one after another: the service rejects concurrent deployment writes.
resource "azurerm_cognitive_deployment" "chat" {
  name                 = local.chat_deployment
  cognitive_account_id = azurerm_cognitive_account.foundry.id

  model {
    format  = "OpenAI"
    name    = var.chat_model.name
    version = var.chat_model.version
  }

  sku {
    name     = var.chat_model.sku
    capacity = var.chat_model.capacity
  }

  depends_on = [azurerm_cognitive_account_project.podium]
}

resource "azurerm_cognitive_deployment" "embedding" {
  name                 = local.embedding_deployment
  cognitive_account_id = azurerm_cognitive_account.foundry.id

  model {
    format  = "OpenAI"
    name    = var.embedding_model.name
    version = var.embedding_model.version
  }

  sku {
    name     = var.embedding_model.sku
    capacity = var.embedding_model.capacity
  }

  depends_on = [azurerm_cognitive_deployment.chat]
}

resource "azurerm_cognitive_deployment" "voice" {
  name                 = local.voice_deployment
  cognitive_account_id = azurerm_cognitive_account.foundry.id

  model {
    format  = "OpenAI"
    name    = var.voice_model.name
    version = var.voice_model.version
  }

  sku {
    name     = var.voice_model.sku
    capacity = var.voice_model.capacity
  }

  depends_on = [azurerm_cognitive_deployment.embedding]
}

# Realtime transcription (gpt-realtime-whisper is realtime-only: no /audio/transcriptions). Kept for live mode (M6).
# Formerly address "transcribe". Existing state needs a one-time local rename (no Azure change):
#   terraform state mv azurerm_cognitive_deployment.transcribe azurerm_cognitive_deployment.realtime_transcribe
# (a moved block is not possible because "transcribe" now exists again for the REST model).

resource "azurerm_cognitive_deployment" "realtime_transcribe" {
  name                 = local.realtime_transcribe_deployment
  cognitive_account_id = azurerm_cognitive_account.foundry.id

  model {
    format  = "OpenAI"
    name    = var.realtime_transcribe_model.name
    version = var.realtime_transcribe_model.version
  }

  sku {
    name     = var.realtime_transcribe_model.sku
    capacity = var.realtime_transcribe_model.capacity
  }

  depends_on = [azurerm_cognitive_deployment.voice]
}

# REST (Audio API) transcription used by POST /api/practice/transcribe.
resource "azurerm_cognitive_deployment" "transcribe" {
  name                 = local.transcribe_deployment
  cognitive_account_id = azurerm_cognitive_account.foundry.id

  model {
    format  = "OpenAI"
    name    = var.transcribe_model.name
    version = var.transcribe_model.version
  }

  sku {
    name     = var.transcribe_model.sku
    capacity = var.transcribe_model.capacity
  }

  depends_on = [azurerm_cognitive_deployment.realtime_transcribe]
}

resource "azurerm_cognitive_deployment" "gpt_live" {
  count = var.enable_gpt_live ? 1 : 0

  name                 = local.gpt_live_deployment
  cognitive_account_id = azurerm_cognitive_account.foundry.id

  model {
    format  = "OpenAI"
    name    = "gpt-live-1"
    version = "2026-09-10"
  }

  sku {
    name     = "GlobalStandard"
    capacity = 1
  }

  depends_on = [azurerm_cognitive_deployment.transcribe]
}

# Comparison realtime transcription deployment (#78), e.g. gpt-live-transcribe. Same realtime-only pattern as
# realtime_transcribe; live mode keeps using REALTIME_TRANSCRIBE_DEPLOYMENT until the comparison is decided.
resource "azurerm_cognitive_deployment" "realtime_transcribe_alt" {
  count = var.realtime_transcribe_alt_model == null ? 0 : 1

  name                 = local.realtime_transcribe_alt_deployment
  cognitive_account_id = azurerm_cognitive_account.foundry.id

  model {
    format  = "OpenAI"
    name    = var.realtime_transcribe_alt_model.name
    version = var.realtime_transcribe_alt_model.version
  }

  sku {
    name     = var.realtime_transcribe_alt_model.sku
    capacity = var.realtime_transcribe_alt_model.capacity
  }

  depends_on = [azurerm_cognitive_deployment.gpt_live]
}
