resource "azurerm_log_analytics_workspace" "main" {
  name                = local.names.log_analytics
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  sku                 = "PerGB2018"
  retention_in_days   = 30
  tags                = local.tags

  # Keyless and private ingestion: Entra-only, ingestion only through the Azure Monitor Private Link Scope.
  local_authentication_enabled   = false
  internet_ingestion_access_type = "Disabled"
  # Demo only: query from public networks so logs can be read in the portal (still needs Entra RBAC). Production
  # should keep this "Disabled" and query via a private network path or jumpbox.
  internet_query_access_type = "Enabled"
}

resource "azurerm_application_insights" "main" {
  name                = local.names.app_insights
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  workspace_id        = azurerm_log_analytics_workspace.main.id
  application_type    = "web"
  tags                = local.tags

  # The app sends telemetry with its system-assigned identity (Monitoring Metrics Publisher, rbac.tf).
  local_authentication_enabled = false
  internet_ingestion_enabled   = false
  # Demo only: query from public networks (still needs Entra RBAC). Production should keep this false and query
  # via a private network path or jumpbox.
  internet_query_enabled = true
}

# Azure Monitor Private Link Scope (AMPLS). AMPLS is a global resource (no location).
resource "azurerm_monitor_private_link_scope" "main" {
  name                  = "${local.base_name}-ampls"
  resource_group_name   = azurerm_resource_group.main.name
  ingestion_access_mode = "PrivateOnly"
  # Demo only: Open so logs can be read from the portal (access still needs Entra RBAC). Production: PrivateOnly
  # with queries from a private network path or jumpbox.
  query_access_mode = "Open"
  tags              = local.tags
}

resource "azurerm_monitor_private_link_scoped_service" "log_analytics" {
  name                = "${local.base_name}-ampls-law"
  resource_group_name = azurerm_resource_group.main.name
  scope_name          = azurerm_monitor_private_link_scope.main.name
  linked_resource_id  = azurerm_log_analytics_workspace.main.id
}

resource "azurerm_monitor_private_link_scoped_service" "app_insights" {
  name                = "${local.base_name}-ampls-appi"
  resource_group_name = azurerm_resource_group.main.name
  scope_name          = azurerm_monitor_private_link_scope.main.name
  linked_resource_id  = azurerm_application_insights.main.id

  # The scope rejects concurrent scoped-resource writes.
  depends_on = [azurerm_monitor_private_link_scoped_service.log_analytics]
}

# One endpoint (subresource "azuremonitor") registered in all five Azure Monitor zones.
# https://learn.microsoft.com/azure/azure-monitor/fundamentals/private-link-configure
resource "azurerm_private_endpoint" "monitor" {
  name                = "${local.base_name}-pe-monitor"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  subnet_id           = local.subnet_pe_id
  tags                = local.tags

  private_service_connection {
    name                           = "monitor"
    private_connection_resource_id = azurerm_monitor_private_link_scope.main.id
    subresource_names              = ["azuremonitor"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "monitor"
    private_dns_zone_ids = [for k in local.monitor_dns_zone_keys : local.dns_zone_ids[k]]
  }

  # Scope the resources first so the workspace-specific records are created with the endpoint.
  depends_on = [
    azurerm_monitor_private_link_scoped_service.log_analytics,
    azurerm_monitor_private_link_scoped_service.app_insights,
    azurerm_private_dns_zone_virtual_network_link.this,
  ]
}
