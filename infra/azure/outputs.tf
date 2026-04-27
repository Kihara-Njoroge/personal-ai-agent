output "resource_group_name" {
  value       = azurerm_resource_group.main.name
  description = "Resource group containing ACA, ACR, Postgres, and Redis."
}

output "acr_login_server" {
  value       = azurerm_container_registry.main.login_server
  description = "Login server for docker push (e.g. myregistry.azurecr.io)."
}

output "acr_name" {
  value       = azurerm_container_registry.main.name
  description = "ACR resource name (short) for az acr login -n."
}

output "postgres_fqdn" {
  value       = azurerm_postgresql_flexible_server.main.fqdn
  description = "PostgreSQL hostname for apps outside Azure (use SSL)."
}

output "postgres_database" {
  value       = azurerm_postgresql_flexible_server_database.app.name
  description = "Application database name."
}

output "postgres_admin_user" {
  value       = azurerm_postgresql_flexible_server.main.administrator_login
  description = "PostgreSQL admin username."
}

output "postgres_admin_password" {
  value       = random_password.pg_admin.result
  sensitive   = true
  description = "PostgreSQL admin password (store in a vault; also injected into API container when deploy_container_apps is true)."
}

output "redis_hostname" {
  value       = var.enable_redis ? azurerm_redis_cache.main[0].hostname : null
  description = "Redis hostname when enable_redis is true."
}

output "redis_primary_key" {
  value       = var.enable_redis ? azurerm_redis_cache.main[0].primary_access_key : null
  sensitive   = true
  description = "Redis access key (sensitive)."
}

output "api_url" {
  value       = var.deploy_container_apps ? "https://${azurerm_container_app.api[0].latest_revision_fqdn}" : null
  description = "Public URL of the API container app (null until deploy_container_apps is true)."
}

output "web_url" {
  value       = var.deploy_container_apps ? "https://${azurerm_container_app.web[0].latest_revision_fqdn}" : null
  description = "Public URL of the static frontend (null until deploy_container_apps is true)."
}

output "container_app_environment_domain" {
  value       = azurerm_container_app_environment.main.default_domain
  description = "ACA environment DNS suffix (for constructing default hostnames)."
}
