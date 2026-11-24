variable "subscription_id" {
  description = "Demo subscription ID. Must match `az account show` before any plan/apply."
  type        = string

  validation {
    condition     = can(regex("^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$", var.subscription_id))
    error_message = "subscription_id must be a GUID."
  }
}

variable "location" {
  description = "Azure region. Must offer every selected model (scripts/preflight.sh checks)."
  type        = string
  default     = "eastus2"
}

variable "name_prefix" {
  description = "Prefix for resource names: <name_prefix>-<environment>-<suffix>."
  type        = string
  default     = "podium"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,11}[a-z0-9]$", var.name_prefix))
    error_message = "name_prefix must be 3-13 lowercase letters, digits or hyphens, starting with a letter (service name length limits)."
  }
}

variable "environment" {
  description = "Environment label used in names."
  type        = string
  default     = "demo"

  validation {
    condition     = can(regex("^[a-z0-9]{2,8}$", var.environment))
    error_message = "environment must be 2-8 lowercase letters or digits."
  }
}

variable "tags" {
  description = "Tags applied to every resource. Add the tags your subscription policy requires."
  type        = map(string)
  default     = {}
}

variable "vnet_address_space" {
  description = "Address space of the VNet created when existing_vnet_id is null."
  type        = list(string)
  default     = ["10.40.0.0/16"]
}

variable "subnet_cidrs" {
  description = "CIDRs for snet-app (VNet integration) and snet-private-endpoints. Ignored for existing_vnet_id."
  type = object({
    app               = string
    private_endpoints = string
  })
  default = {
    app               = "10.40.0.0/24"
    private_endpoints = "10.40.1.0/24"
  }
}

variable "existing_vnet_id" {
  description = "Bring your own VNet. It must contain subnets named snet-app (delegated to Microsoft.Web/serverFarms) and snet-private-endpoints."
  type        = string
  default     = null
}

variable "create_private_dns_zones" {
  description = "Create and link the privatelink DNS zones. When false, supply existing_private_dns_zone_ids."
  type        = bool
  default     = true
}

variable "existing_private_dns_zone_ids" {
  description = "Existing private DNS zone IDs. Keys: cognitiveservices, openai, services_ai, search, postgres, monitor, oms, ods, agentsvc, blob, vault (vault only with enable_key_vault)."
  type        = map(string)
  default     = {}

  validation {
    condition = var.create_private_dns_zones || alltrue([
      for k in concat(
        ["cognitiveservices", "openai", "services_ai", "search", "postgres", "monitor", "oms", "ods", "agentsvc", "blob"],
        var.enable_key_vault ? ["vault"] : []
      ) : contains(keys(var.existing_private_dns_zone_ids), k)
    ])
    error_message = "When create_private_dns_zones = false, existing_private_dns_zone_ids needs the keys cognitiveservices, openai, services_ai, search, postgres, monitor, oms, ods, agentsvc, blob (and vault when enable_key_vault = true)."
  }
}

variable "route_all_outbound_through_vnet" {
  description = "Route all App Service outbound traffic through the VNet. Needs an egress path from snet-app for Entra metadata and the Python index (see infra/README.md, egress)."
  type        = bool
  default     = true
}

variable "allowed_ip_cidrs" {
  description = "Optional inbound allow-list for the web app, in addition to Entra sign-in. Empty = no IP restriction."
  type        = list(string)
  default     = []
}

variable "entra_auth_client_id" {
  description = "Client (application) ID of the Entra app registration with app roles Executive, IR, Admin."
  type        = string

  validation {
    condition     = can(regex("^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$", var.entra_auth_client_id))
    error_message = "entra_auth_client_id must be a GUID."
  }
}

variable "app_service_sku" {
  description = "App Service plan SKU. B1 does not support always_on; the demo subscription governance resets the plan to B1 nightly."
  type        = string
  default     = "B1"
}

variable "python_version" {
  description = "Python runtime version for the web app."
  type        = string
  default     = "3.12"
}

variable "search_sku" {
  description = "Azure AI Search SKU: basic or standard."
  type        = string
  default     = "basic"

  validation {
    condition     = contains(["basic", "standard"], var.search_sku)
    error_message = "search_sku must be basic or standard."
  }
}

variable "postgres_sku" {
  description = "PostgreSQL Flexible Server SKU. General Purpose by default because Burstable SKUs were unavailable in westus3."
  type        = string
  default     = "GP_Standard_D2ds_v5"
}

variable "postgres_version" {
  description = "PostgreSQL major version."
  type        = string
  default     = "16"
}

variable "enable_key_vault" {
  description = "Deploy an optional Key Vault (RBAC, purge protection, private endpoint). The design is keyless, so off by default."
  type        = bool
  default     = false
}

variable "chat_model" {
  description = "Chat model deployment (picker, splitter, grader, coach, key points)."
  type = object({
    name     = string
    version  = string
    sku      = string
    capacity = number
  })
  default = {
    name     = "gpt-5.6-luna"
    version  = "2026-07-09"
    sku      = "GlobalStandard"
    capacity = 50
  }
}

variable "embedding_model" {
  description = "Embedding model deployment."
  type = object({
    name       = string
    version    = string
    sku        = string
    capacity   = number
    dimensions = number
  })
  default = {
    name       = "text-embedding-3-small"
    version    = "1"
    sku        = "GlobalStandard"
    capacity   = 50
    dimensions = 1536
  }
}

variable "voice_model" {
  description = "Realtime voice model deployment. Replace the placeholders with the name/version scripts/preflight.sh lists for your region."
  type = object({
    name     = string
    version  = string
    sku      = string
    capacity = number
  })
  default = {
    name     = "<verify gpt-realtime name>"
    version  = "<verify>"
    sku      = "GlobalStandard"
    capacity = 1
  }

  validation {
    condition     = !can(regex("[<>]", var.voice_model.name)) && !can(regex("[<>]", var.voice_model.version))
    error_message = "voice_model still holds the <verify ...> placeholders. Set the real model name and version in terraform.tfvars (see scripts/preflight.sh output)."
  }
}

variable "transcribe_model" {
  description = "REST (Audio API) transcription model deployment, for example gpt-transcribe. Must support /audio/transcriptions; gpt-realtime-whisper does not. Replace the placeholders with the name/version scripts/preflight.sh lists for your region."
  type = object({
    name     = string
    version  = string
    sku      = string
    capacity = number
  })
  default = {
    name     = "<verify transcription model>"
    version  = "<verify>"
    sku      = "GlobalStandard"
    capacity = 10
  }

  validation {
    condition     = !can(regex("[<>]", var.transcribe_model.name)) && !can(regex("[<>]", var.transcribe_model.version))
    error_message = "transcribe_model still holds the <verify ...> placeholders. Set the real model name and version in terraform.tfvars (see scripts/preflight.sh output)."
  }
}

# Not in the original SQUAD_BOOTSTRAP.md 9.3: live mode (M6) streams audio through the Realtime API, which needs a realtime-only transcription model.
variable "realtime_transcribe_model" {
  description = "Realtime-only transcription deployment (REALTIME_TRANSCRIBE_DEPLOYMENT) for live mode. Not usable for the REST transcribe endpoint."
  type = object({
    name     = string
    version  = string
    sku      = string
    capacity = number
  })
  default = {
    name     = "gpt-realtime-whisper"
    version  = "2026-05-06"
    sku      = "GlobalStandard"
    capacity = 1
  }
}

# Not in SQUAD_BOOTSTRAP.md 9.3 (#78): a second realtime transcription deployment to compare against
# realtime_transcribe_model. Additive only; REALTIME_TRANSCRIBE_DEPLOYMENT is unchanged. null = not deployed.
variable "realtime_transcribe_alt_model" {
  description = "Optional comparison realtime transcription deployment (REALTIME_TRANSCRIBE_DEPLOYMENT_ALT), for example gpt-live-transcribe. Set to null where the region does not offer it."
  type = object({
    name     = string
    version  = string
    sku      = string
    capacity = number
  })
  nullable = true
  default = {
    name     = "gpt-live-transcribe"
    version  = "2026-07-28"
    sku      = "GlobalStandard"
    capacity = 1
  }
}

variable "enable_gpt_live" {
  description = "Deploy gpt-live-1 (2026-09-10). The region must offer it."
  type        = bool
  default     = false
}

variable "enable_speech_diarization" {
  description = "Set SPEECH_DIARIZATION_ENABLED and SPEECH_RESOURCE_ID (Speech runs on the Foundry resource)."
  type        = bool
  default     = false
}

# Not in SQUAD_BOOTSTRAP.md 9.3: needed so the PIP_INDEX_URL app setting (section 8) can be set by Terraform (no drift).
# Required with no default: an unset value would let the App Service build install from public PyPI (guardrail 12).
variable "pip_index_url" {
  description = "Approved Python package index URL (<approved-python-index-url>) for the build-time pip install (PIP_INDEX_URL). HTTPS only; never embed feed credentials in the URL."
  type        = string

  validation {
    condition     = can(regex("^https://[^/@[:space:]]+(/[^@[:space:]]*)?$", var.pip_index_url))
    error_message = "pip_index_url must be the approved Python index as an https:// URL with no embedded credentials (no user:pass@ or token@) and no spaces. Replace the <approved-python-index-url> placeholder."
  }
}
