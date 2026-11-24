data "azurerm_client_config" "current" {}

resource "random_string" "suffix" {
  length  = 5
  lower   = true
  upper   = false
  numeric = true
  special = false
}

locals {
  suffix    = random_string.suffix.result
  base_name = "${var.name_prefix}-${var.environment}-${local.suffix}"

  # Key Vault names are limited to 24 characters.
  kv_name = "${trimsuffix(substr("${var.name_prefix}-${var.environment}", 0, 24 - length(local.suffix) - 4), "-")}-${local.suffix}-kv"

  names = {
    resource_group = "rg-${local.base_name}"
    foundry        = "${local.base_name}-foundry"
    project        = "${local.base_name}-project"
    search         = "${local.base_name}-search"
    postgres       = "${local.base_name}-pg"
    plan           = "${local.base_name}-plan"
    app            = "${local.base_name}-app"
    vnet           = "${local.base_name}-vnet"
    log_analytics  = "${local.base_name}-law"
    app_insights   = "${local.base_name}-appi"
    key_vault      = local.kv_name
  }

  tags = merge(
    {
      workload    = "podium"
      environment = var.environment
      managed-by  = "terraform"
    },
    var.tags
  )

  tenant_id = data.azurerm_client_config.current.tenant_id

  chat_deployment                = var.chat_model.name
  embedding_deployment           = var.embedding_model.name
  voice_deployment               = var.voice_model.name
  transcribe_deployment          = var.transcribe_model.name
  realtime_transcribe_deployment = var.realtime_transcribe_model.name
  gpt_live_deployment            = "gpt-live-1"
  realtime_transcribe_alt_deployment = (
    var.realtime_transcribe_alt_model == null ? "" : var.realtime_transcribe_alt_model.name
  )
}

resource "azurerm_resource_group" "main" {
  name     = local.names.resource_group
  location = var.location
  tags     = local.tags
}

resource "azurerm_key_vault" "main" {
  count = var.enable_key_vault ? 1 : 0

  name                = local.names.key_vault
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tenant_id           = local.tenant_id
  sku_name            = "standard"
  tags                = local.tags

  rbac_authorization_enabled    = true
  purge_protection_enabled      = true
  soft_delete_retention_days    = 7
  public_network_access_enabled = false

  network_acls {
    default_action = "Deny"
    bypass         = "None"
  }
}
