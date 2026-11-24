output "resource_group" {
  description = "Resource group name."
  value       = azurerm_resource_group.main.name
}

output "app_name" {
  description = "App Service name (also the PostgreSQL Entra administrator name and PGUSER)."
  value       = azurerm_linux_web_app.main.name
}

output "app_url" {
  description = "Public URL of the web app (Entra sign-in required)."
  value       = "https://${azurerm_linux_web_app.main.default_hostname}"
}

output "foundry_account" {
  description = "Foundry resource (Cognitive Services account) name."
  value       = azurerm_cognitive_account.foundry.name
}

output "foundry_project" {
  description = "Foundry project name."
  value       = azurerm_cognitive_account_project.podium.name
}

output "foundry_project_endpoint" {
  description = "Foundry project endpoint used by azure-ai-projects."
  value       = "https://${azurerm_cognitive_account.foundry.custom_subdomain_name}.services.ai.azure.com/api/projects/${azurerm_cognitive_account_project.podium.name}"
}

# Not in SQUAD_BOOTSTRAP.md 9.4 (#78); additive.
output "realtime_transcribe_alt_deployment" {
  description = "Comparison realtime transcription deployment name (REALTIME_TRANSCRIBE_DEPLOYMENT_ALT); empty when not deployed."
  value       = local.realtime_transcribe_alt_deployment
}

output "search_service" {
  description = "Azure AI Search service name."
  value       = azurerm_search_service.main.name
}

output "postgres_fqdn" {
  description = "PostgreSQL Flexible Server FQDN (resolves to a private IP inside the VNet)."
  value       = azurerm_postgresql_flexible_server.main.fqdn
}

output "private_endpoint_ips" {
  description = "Private IPs of the private endpoints."
  value = merge(
    {
      foundry  = azurerm_private_endpoint.foundry.private_service_connection[0].private_ip_address
      search   = azurerm_private_endpoint.search.private_service_connection[0].private_ip_address
      postgres = azurerm_private_endpoint.postgres.private_service_connection[0].private_ip_address
    },
    var.enable_key_vault ? { keyvault = azurerm_private_endpoint.key_vault[0].private_service_connection[0].private_ip_address } : {}
  )
}

output "storage_accounts_created" {
  description = "Always 0: this design uses no Azure Storage accounts."
  value       = 0
}

output "deploy_command" {
  description = "Deploys app/, data/ and requirements.txt to the web app (Entra-authenticated zip deploy)."
  value       = "./scripts/package-app.sh"
}
