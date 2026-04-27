variable "location" {
  type        = string
  description = "Azure region (e.g. eastus2)."
  default     = "eastus2"
}

variable "project" {
  type        = string
  description = "Short name prefix for resources (letters/digits, globally unique names derive from this)."
  default     = "paiagent"
}

variable "postgres_database_name" {
  type    = string
  default = "pai"
}

variable "deploy_container_apps" {
  type        = bool
  description = "Set true only after images pai-api and pai-web exist in ACR (see README bootstrap)."
  default     = false
}

variable "enable_redis" {
  type        = bool
  description = "Provision Azure Cache for Redis (Basic). Disable to save cost while iterating."
  default     = true
}

variable "api_image_tag" {
  type    = string
  default = "latest"
}

variable "web_image_tag" {
  type    = string
  default = "latest"
}

variable "openai_api_key" {
  type        = string
  description = "OpenAI API key for the API container (sensitive). Can be empty and set later via Azure Portal or az CLI."
  default     = ""
  sensitive   = true
}

variable "secret_key" {
  type        = string
  description = "FastAPI JWT signing secret (sensitive)."
  sensitive   = true
}

variable "google_client_id" {
  type        = string
  description = "Optional: Google OAuth client ID for backend."
  default     = ""
}

variable "google_client_secret" {
  type        = string
  description = "Optional: Google OAuth client secret."
  default     = ""
  sensitive   = true
}
