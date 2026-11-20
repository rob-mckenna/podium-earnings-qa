resource "azurerm_postgresql_flexible_server" "main" {
  name                = local.names.postgres
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  version             = var.postgres_version
  sku_name            = var.postgres_sku
  storage_mb          = 32768
  tags                = local.tags

  backup_retention_days         = 7
  geo_redundant_backup_enabled  = false
  public_network_access_enabled = false

  # Entra-only: no administrator login or password exists.
  authentication {
    active_directory_auth_enabled = true
    password_auth_enabled         = false
    tenant_id                     = local.tenant_id
  }

  lifecycle {
    ignore_changes = [zone]
  }
}

# The server rejects concurrent writes, so the child resources are chained.
resource "azurerm_postgresql_flexible_server_active_directory_administrator" "app" {
  server_name         = azurerm_postgresql_flexible_server.main.name
  resource_group_name = azurerm_resource_group.main.name
  tenant_id           = local.tenant_id
  object_id           = azurerm_linux_web_app.main.identity[0].principal_id
  principal_name      = azurerm_linux_web_app.main.name
  principal_type      = "ServicePrincipal"
}

resource "azurerm_postgresql_flexible_server_configuration" "extensions" {
  name      = "azure.extensions"
  server_id = azurerm_postgresql_flexible_server.main.id
  value     = "VECTOR"

  depends_on = [azurerm_postgresql_flexible_server_active_directory_administrator.app]
}

resource "azurerm_postgresql_flexible_server_database" "podium" {
  name      = "podium"
  server_id = azurerm_postgresql_flexible_server.main.id
  charset   = "UTF8"
  collation = "en_US.utf8"

  depends_on = [azurerm_postgresql_flexible_server_configuration.extensions]
}
