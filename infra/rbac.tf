locals {
  role_definition_prefix = "/subscriptions/${var.subscription_id}/providers/Microsoft.Authorization/roleDefinitions"

  # Role definition IDs avoid depending on role names reaching the tenant.
  # https://learn.microsoft.com/azure/role-based-access-control/built-in-roles
  role_ids = {
    cognitive_services_openai_user = "5e0bd9bd-7b93-4f28-af87-19fc36ad61bd"
    cognitive_services_user        = "a97b65f3-24c7-4388-baec-2e87135dc908"
    foundry_user                   = "53ca6127-db72-4b80-b1b0-d745d6d5456d" # "Foundry User", formerly "Azure AI User"
    search_index_data_contributor  = "8ebe5a00-799e-43f5-93ac-243d3dce84a7"
    search_service_contributor     = "7ca78c08-252a-4471-8644-bb5ff32d4ba0"
    key_vault_secrets_user         = "4633458b-17de-408a-b874-0445c86b69e6"
    key_vault_administrator        = "00482a5a-887f-4fb3-b363-3b7fe8e74483"
    monitoring_metrics_publisher   = "3913510d-42f4-4e42-8a64-420c390055eb"
  }

  app_principal_id = azurerm_linux_web_app.main.identity[0].principal_id

  # App system-assigned identity.
  app_role_assignments = {
    foundry_openai_user   = { scope = azurerm_cognitive_account.foundry.id, role = "cognitive_services_openai_user" }
    foundry_user_services = { scope = azurerm_cognitive_account.foundry.id, role = "cognitive_services_user" }
    foundry_project_user  = { scope = azurerm_cognitive_account_project.podium.id, role = "foundry_user" }
    search_index_data     = { scope = azurerm_search_service.main.id, role = "search_index_data_contributor" }
    search_service        = { scope = azurerm_search_service.main.id, role = "search_service_contributor" }
    app_insights_publish  = { scope = azurerm_application_insights.main.id, role = "monitoring_metrics_publisher" }
  }
}

resource "azurerm_role_assignment" "app" {
  for_each = local.app_role_assignments

  scope              = each.value.scope
  role_definition_id = "${local.role_definition_prefix}/${local.role_ids[each.value.role]}"
  principal_id       = local.app_principal_id
  principal_type     = "ServicePrincipal"
}

resource "azurerm_role_assignment" "app_key_vault_secrets_user" {
  count = var.enable_key_vault ? 1 : 0

  scope              = azurerm_key_vault.main[0].id
  role_definition_id = "${local.role_definition_prefix}/${local.role_ids.key_vault_secrets_user}"
  principal_id       = local.app_principal_id
  principal_type     = "ServicePrincipal"
}

# Deployer (whoever runs terraform apply).
resource "azurerm_role_assignment" "deployer_foundry_user" {
  scope              = azurerm_cognitive_account_project.podium.id
  role_definition_id = "${local.role_definition_prefix}/${local.role_ids.foundry_user}"
  principal_id       = data.azurerm_client_config.current.object_id
}

resource "azurerm_role_assignment" "deployer_key_vault_administrator" {
  count = var.enable_key_vault ? 1 : 0

  scope              = azurerm_key_vault.main[0].id
  role_definition_id = "${local.role_definition_prefix}/${local.role_ids.key_vault_administrator}"
  principal_id       = data.azurerm_client_config.current.object_id
}
