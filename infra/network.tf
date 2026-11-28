locals {
  create_vnet = var.existing_vnet_id == null

  # Resource group and name of a bring-your-own VNet, parsed from its resource ID.
  byo_vnet_parts = local.create_vnet ? [] : split("/", var.existing_vnet_id)
  byo_vnet_rg    = local.create_vnet ? null : local.byo_vnet_parts[4]
  byo_vnet_name  = local.create_vnet ? null : local.byo_vnet_parts[8]

  vnet_id       = local.create_vnet ? azurerm_virtual_network.main[0].id : var.existing_vnet_id
  subnet_app_id = local.create_vnet ? azurerm_subnet.app[0].id : data.azurerm_subnet.byo_app[0].id
  subnet_pe_id  = local.create_vnet ? azurerm_subnet.private_endpoints[0].id : data.azurerm_subnet.byo_pe[0].id
  # Azure Monitor Private Link Scope zones (monitoring.tf). "blob" is a DNS zone for the Azure Monitor agent
  # solution-pack endpoint, not a storage account in this deployment.
  monitor_dns_zone_keys = ["monitor", "oms", "ods", "agentsvc", "blob"]
  dns_zone_keys = concat(
    ["cognitiveservices", "openai", "services_ai", "search", "postgres"],
    local.monitor_dns_zone_keys,
    var.enable_key_vault ? ["vault"] : []
  )
  dns_zone_names_all = {
    cognitiveservices = "privatelink.cognitiveservices.azure.com"
    openai            = "privatelink.openai.azure.com"
    services_ai       = "privatelink.services.ai.azure.com"
    search            = "privatelink.search.windows.net"
    postgres          = "privatelink.postgres.database.azure.com"
    vault             = "privatelink.vaultcore.azure.net"
    monitor           = "privatelink.monitor.azure.com"
    oms               = "privatelink.oms.opinsights.azure.com"
    ods               = "privatelink.ods.opinsights.azure.com"
    agentsvc          = "privatelink.agentsvc.azure-automation.net"
    blob              = "privatelink.blob.core.windows.net"
  }
  dns_zone_names = { for k in local.dns_zone_keys : k => local.dns_zone_names_all[k] }
  dns_zone_ids   = var.create_private_dns_zones ? { for k, z in azurerm_private_dns_zone.this : k => z.id } : var.existing_private_dns_zone_ids
}

resource "azurerm_virtual_network" "main" {
  count = local.create_vnet ? 1 : 0

  name                = local.names.vnet
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  address_space       = var.vnet_address_space
  tags                = local.tags
}

resource "azurerm_subnet" "app" {
  count = local.create_vnet ? 1 : 0

  name                 = "snet-app"
  resource_group_name  = azurerm_resource_group.main.name
  virtual_network_name = azurerm_virtual_network.main[0].name
  address_prefixes     = [var.subnet_cidrs.app]

  delegation {
    name = "app-service"
    service_delegation {
      name    = "Microsoft.Web/serverFarms"
      actions = ["Microsoft.Network/virtualNetworks/subnets/action"]
    }
  }
}

resource "azurerm_subnet" "private_endpoints" {
  count = local.create_vnet ? 1 : 0

  name                              = "snet-private-endpoints"
  resource_group_name               = azurerm_resource_group.main.name
  virtual_network_name              = azurerm_virtual_network.main[0].name
  address_prefixes                  = [var.subnet_cidrs.private_endpoints]
  private_endpoint_network_policies = "Enabled"
}

data "azurerm_subnet" "byo_app" {
  count = local.create_vnet ? 0 : 1

  name                 = "snet-app"
  virtual_network_name = local.byo_vnet_name
  resource_group_name  = local.byo_vnet_rg
}

data "azurerm_subnet" "byo_pe" {
  count = local.create_vnet ? 0 : 1

  name                 = "snet-private-endpoints"
  virtual_network_name = local.byo_vnet_name
  resource_group_name  = local.byo_vnet_rg
}

resource "azurerm_network_security_group" "app" {
  count = local.create_vnet ? 1 : 0

  name                = "${local.base_name}-nsg-app"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags

  # Outbound to the private endpoints (HTTPS, PostgreSQL) and to Entra / the Python index over HTTPS.
  security_rule {
    name                       = "allow-outbound-private-endpoints"
    priority                   = 100
    direction                  = "Outbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_ranges    = ["443", "5432"]
    source_address_prefix      = var.subnet_cidrs.app
    destination_address_prefix = var.subnet_cidrs.private_endpoints
  }

  security_rule {
    name                       = "allow-outbound-https"
    priority                   = 110
    direction                  = "Outbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_range     = "443"
    source_address_prefix      = var.subnet_cidrs.app
    destination_address_prefix = "Internet"
  }

  security_rule {
    name                       = "allow-outbound-dns"
    priority                   = 120
    direction                  = "Outbound"
    access                     = "Allow"
    protocol                   = "*"
    source_port_range          = "*"
    destination_port_range     = "53"
    source_address_prefix      = var.subnet_cidrs.app
    destination_address_prefix = "*"
  }
}

resource "azurerm_subnet_network_security_group_association" "app" {
  count = local.create_vnet ? 1 : 0

  subnet_id                 = azurerm_subnet.app[0].id
  network_security_group_id = azurerm_network_security_group.app[0].id
}

resource "azurerm_network_security_group" "private_endpoints" {
  count = local.create_vnet ? 1 : 0

  name                = "${local.base_name}-nsg-pe"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags

  security_rule {
    name                       = "allow-inbound-from-app"
    priority                   = 100
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_ranges    = ["443", "5432"]
    source_address_prefix      = var.subnet_cidrs.app
    destination_address_prefix = var.subnet_cidrs.private_endpoints
  }

  security_rule {
    name                       = "deny-all-other-inbound"
    priority                   = 4000
    direction                  = "Inbound"
    access                     = "Deny"
    protocol                   = "*"
    source_port_range          = "*"
    destination_port_range     = "*"
    source_address_prefix      = "*"
    destination_address_prefix = "*"
  }
}

resource "azurerm_subnet_network_security_group_association" "private_endpoints" {
  count = local.create_vnet ? 1 : 0

  subnet_id                 = azurerm_subnet.private_endpoints[0].id
  network_security_group_id = azurerm_network_security_group.private_endpoints[0].id
}

resource "azurerm_private_dns_zone" "this" {
  for_each = var.create_private_dns_zones ? local.dns_zone_names : {}

  name                = each.value
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "this" {
  for_each = var.create_private_dns_zones ? local.dns_zone_names : {}

  name                 = "link-${each.key}"
  private_dns_zone_id  = azurerm_private_dns_zone.this[each.key].id
  virtual_network_id   = local.vnet_id
  registration_enabled = false
  tags                 = local.tags
}

# Private endpoints. Foundry is created after the model deployments (see ai.tf): the account rejects
# concurrent writes while a deployment is provisioning.
resource "azurerm_private_endpoint" "foundry" {
  name                = "${local.base_name}-pe-foundry"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  subnet_id           = local.subnet_pe_id
  tags                = local.tags

  private_service_connection {
    name                           = "foundry"
    private_connection_resource_id = azurerm_cognitive_account.foundry.id
    subresource_names              = ["account"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name = "foundry"
    private_dns_zone_ids = [
      local.dns_zone_ids["cognitiveservices"],
      local.dns_zone_ids["openai"],
      local.dns_zone_ids["services_ai"],
    ]
  }

  depends_on = [
    azurerm_cognitive_account_project.podium,
    azurerm_cognitive_deployment.chat,
    azurerm_cognitive_deployment.embedding,
    azurerm_cognitive_deployment.voice,
    azurerm_cognitive_deployment.realtime_transcribe,
    azurerm_cognitive_deployment.transcribe,
    azurerm_cognitive_deployment.gpt_live,
    azurerm_cognitive_deployment.realtime_transcribe_alt,
    azurerm_private_dns_zone_virtual_network_link.this,
  ]
}

resource "azurerm_private_endpoint" "search" {
  name                = "${local.base_name}-pe-search"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  subnet_id           = local.subnet_pe_id
  tags                = local.tags

  private_service_connection {
    name                           = "search"
    private_connection_resource_id = azurerm_search_service.main.id
    subresource_names              = ["searchService"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "search"
    private_dns_zone_ids = [local.dns_zone_ids["search"]]
  }

  depends_on = [azurerm_private_dns_zone_virtual_network_link.this]
}

resource "azurerm_private_endpoint" "postgres" {
  name                = "${local.base_name}-pe-postgres"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  subnet_id           = local.subnet_pe_id
  tags                = local.tags

  private_service_connection {
    name                           = "postgres"
    private_connection_resource_id = azurerm_postgresql_flexible_server.main.id
    subresource_names              = ["postgresqlServer"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "postgres"
    private_dns_zone_ids = [local.dns_zone_ids["postgres"]]
  }

  # The server rejects concurrent writes; wait for its configuration, database and admin.
  depends_on = [
    azurerm_postgresql_flexible_server_active_directory_administrator.app,
    azurerm_postgresql_flexible_server_configuration.extensions,
    azurerm_postgresql_flexible_server_database.podium,
    azurerm_private_dns_zone_virtual_network_link.this,
  ]
}

resource "azurerm_private_endpoint" "key_vault" {
  count = var.enable_key_vault ? 1 : 0

  name                = "${local.base_name}-pe-keyvault"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  subnet_id           = local.subnet_pe_id
  tags                = local.tags

  private_service_connection {
    name                           = "keyvault"
    private_connection_resource_id = azurerm_key_vault.main[0].id
    subresource_names              = ["vault"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "keyvault"
    private_dns_zone_ids = [local.dns_zone_ids["vault"]]
  }

  depends_on = [azurerm_private_dns_zone_virtual_network_link.this]
}
