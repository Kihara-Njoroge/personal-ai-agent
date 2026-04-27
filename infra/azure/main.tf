resource "random_id" "suffix" {
  byte_length = 2
}

resource "random_password" "pg_admin" {
  length  = 24
  special = true
}

locals {
  name_raw  = join("", regexall("[a-z0-9]", lower(var.project)))
  name_safe = substr(length(local.name_raw) > 0 ? local.name_raw : "paiagent", 0, 12)
  acr_name  = "${local.name_safe}${random_id.suffix.hex}"
  # ACR names: 5-50 alphanumeric only
  pg_server_name = "${local.name_safe}-pg-${random_id.suffix.hex}"
  redis_name     = "${local.name_safe}-redis-${random_id.suffix.hex}"
  cae_name       = "${local.name_safe}-cae"
  api_app_name   = "${local.name_safe}-api"
  web_app_name   = "${local.name_safe}-web"
}

resource "azurerm_resource_group" "main" {
  name     = "${local.name_safe}-rg"
  location = var.location
}

resource "azurerm_container_registry" "main" {
  name                = local.acr_name
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  sku                 = "Basic"
  admin_enabled       = false
}

resource "azurerm_log_analytics_workspace" "main" {
  name                = "${local.name_safe}-logs"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  sku                 = "PerGB2018"
  retention_in_days   = 30
}

resource "azurerm_container_app_environment" "main" {
  name                       = local.cae_name
  resource_group_name        = azurerm_resource_group.main.name
  location                   = azurerm_resource_group.main.location
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id
}

resource "azurerm_postgresql_flexible_server" "main" {
  name                          = local.pg_server_name
  resource_group_name           = azurerm_resource_group.main.name
  location                      = azurerm_resource_group.main.location
  version                       = "15"
  administrator_login           = "paiadmin"
  administrator_password        = random_password.pg_admin.result
  storage_mb                    = 32768
  sku_name                      = "B_Standard_B1ms"
  backup_retention_days         = 7
  geo_redundant_backup_enabled  = false
  public_network_access_enabled = true

  authentication {
    active_directory_auth_enabled = false
    password_auth_enabled         = true
  }
}

resource "azurerm_postgresql_flexible_server_firewall_rule" "azure_services" {
  name             = "allow-azure-internal"
  server_id        = azurerm_postgresql_flexible_server.main.id
  start_ip_address = "0.0.0.0"
  end_ip_address   = "0.0.0.0"
}

resource "azurerm_postgresql_flexible_server_database" "app" {
  name      = var.postgres_database_name
  server_id = azurerm_postgresql_flexible_server.main.id
  charset   = "UTF8"
  collation = "en_US.utf8"
}

resource "azurerm_redis_cache" "main" {
  count               = var.enable_redis ? 1 : 0
  name                = replace(local.redis_name, "-", "")
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  capacity            = 0
  family              = "C"
  sku_name            = "Basic"
  minimum_tls_version = "1.2"
}

resource "azurerm_user_assigned_identity" "acr_pull" {
  name                = "${local.name_safe}-acr-pull"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
}

resource "azurerm_role_assignment" "acr_pull" {
  scope                = azurerm_container_registry.main.id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.acr_pull.principal_id
}

locals {
  acr_server = azurerm_container_registry.main.login_server
  api_image  = "${local.acr_server}/pai-api:${var.api_image_tag}"
  web_image  = "${local.acr_server}/pai-web:${var.web_image_tag}"

  redis_host = var.enable_redis ? azurerm_redis_cache.main[0].hostname : "127.0.0.1"
  redis_port = var.enable_redis ? azurerm_redis_cache.main[0].ssl_port : 6379
  redis_key  = var.enable_redis ? azurerm_redis_cache.main[0].primary_access_key : ""

  # ACA default hostname pattern (used for CORS/HOST until apps are created).
  cae_default_domain = azurerm_container_app_environment.main.default_domain
  api_public_url     = "https://${local.api_app_name}.${local.cae_default_domain}"
  web_public_url     = "https://${local.web_app_name}.${local.cae_default_domain}"
  cors_origins       = "${local.web_public_url},${local.api_public_url}"
}

resource "azurerm_container_app" "api" {
  count                        = var.deploy_container_apps ? 1 : 0
  name                         = local.api_app_name
  container_app_environment_id = azurerm_container_app_environment.main.id
  resource_group_name          = azurerm_resource_group.main.name
  revision_mode                = "Single"

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.acr_pull.id]
  }

  registry {
    server   = azurerm_container_registry.main.login_server
    identity = azurerm_user_assigned_identity.acr_pull.id
  }

  ingress {
    external_enabled           = true
    target_port                = 8000
    transport                  = "auto"
    allow_insecure_connections = false

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  secret {
    name  = "pg-password"
    value = random_password.pg_admin.result
  }

  secret {
    name  = "jwt-secret"
    value = var.secret_key
  }

  dynamic "secret" {
    for_each = length(trimspace(var.openai_api_key)) > 0 ? [1] : []
    content {
      name  = "openai-key"
      value = var.openai_api_key
    }
  }

  dynamic "secret" {
    for_each = var.enable_redis ? [1] : []
    content {
      name  = "redis-key"
      value = local.redis_key
    }
  }

  dynamic "secret" {
    for_each = length(trimspace(var.google_client_secret)) > 0 ? [1] : []
    content {
      name  = "google-client-secret"
      value = var.google_client_secret
    }
  }

  template {
    min_replicas = 0
    max_replicas = 2

    container {
      name   = "api"
      image  = local.api_image
      cpu    = 0.5
      memory = "1.0Gi"

      env {
        name  = "APP_ENV"
        value = "production"
      }
      env {
        name  = "DEBUG"
        value = "false"
      }
      env {
        name  = "POSTGRES_HOST"
        value = azurerm_postgresql_flexible_server.main.fqdn
      }
      env {
        name  = "POSTGRES_PORT"
        value = "5432"
      }
      env {
        name  = "POSTGRES_USER"
        value = azurerm_postgresql_flexible_server.main.administrator_login
      }
      env {
        name        = "POSTGRES_PASSWORD"
        secret_name = "pg-password"
      }
      env {
        name  = "POSTGRES_DB"
        value = var.postgres_database_name
      }
      env {
        name  = "POSTGRES_SSL_MODE"
        value = "require"
      }
      env {
        name  = "REDIS_HOST"
        value = local.redis_host
      }
      env {
        name  = "REDIS_PORT"
        value = tostring(local.redis_port)
      }
      env {
        name  = "REDIS_SSL"
        value = var.enable_redis ? "true" : "false"
      }
      dynamic "env" {
        for_each = var.enable_redis ? [1] : []
        content {
          name        = "REDIS_PASSWORD"
          secret_name = "redis-key"
        }
      }
      env {
        name        = "SECRET_KEY"
        secret_name = "jwt-secret"
      }
      dynamic "env" {
        for_each = length(trimspace(var.openai_api_key)) > 0 ? [1] : []
        content {
          name        = "OPENAI_API_KEY"
          secret_name = "openai-key"
        }
      }
      env {
        name  = "HOST"
        value = local.api_public_url
      }
      env {
        name  = "CORS_ORIGINS"
        value = local.cors_origins
      }
      env {
        name  = "ALLOWED_HOSTS"
        value = "*"
      }
      env {
        name  = "SECURE_COOKIES"
        value = "true"
      }
      env {
        name  = "GOOGLE_CLIENT_ID"
        value = var.google_client_id
      }
      dynamic "env" {
        for_each = length(trimspace(var.google_client_secret)) > 0 ? [1] : []
        content {
          name        = "GOOGLE_CLIENT_SECRET"
          secret_name = "google-client-secret"
        }
      }
    }
  }

  depends_on = [azurerm_role_assignment.acr_pull]
}

resource "azurerm_container_app" "web" {
  count                        = var.deploy_container_apps ? 1 : 0
  name                         = local.web_app_name
  container_app_environment_id = azurerm_container_app_environment.main.id
  resource_group_name          = azurerm_resource_group.main.name
  revision_mode                = "Single"

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.acr_pull.id]
  }

  registry {
    server   = azurerm_container_registry.main.login_server
    identity = azurerm_user_assigned_identity.acr_pull.id
  }

  ingress {
    external_enabled           = true
    target_port                = 8080
    transport                  = "auto"
    allow_insecure_connections = false

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = 0
    max_replicas = 2

    container {
      name   = "web"
      image  = local.web_image
      cpu    = 0.25
      memory = "0.5Gi"
    }
  }

  depends_on = [azurerm_role_assignment.acr_pull]
}
