terraform {
  required_version = ">= 1.9.0"

  # Local state only. Never a storage-account backend (SQUAD_BOOTSTRAP.md guardrail 8; see README for options).

  required_providers {
    # 5.14.0 is the latest stable release and includes azurerm_cognitive_account_project.
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "= 5.14.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "= 3.9.1"
    }
  }
}

provider "azurerm" {
  subscription_id = var.subscription_id

  # scripts/preflight.sh registers the resource providers; Terraform must not register anything on its own.
  resource_provider_registrations = "none"

  features {
    key_vault {
      purge_soft_delete_on_destroy    = false
      recover_soft_deleted_key_vaults = false
    }
  }
}
