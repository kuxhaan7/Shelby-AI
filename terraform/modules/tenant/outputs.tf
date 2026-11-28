output "service_url" {
  description = "Cloud Run URL for this tenant."
  value       = google_cloud_run_v2_service.tenant.uri
}

output "data_bucket" {
  description = "GCS bucket mounted at /data for this tenant."
  value       = google_storage_bucket.data.name
}

output "service_account" {
  description = "Runtime service account email for this tenant."
  value       = google_service_account.tenant.email
}

output "secret_names" {
  description = "Secret Manager IDs for this tenant (namespaced)."
  value       = [for s in google_secret_manager_secret.tenant : s.secret_id]
}

output "database_connection_name" {
  description = "Cloud SQL instance connection name (project:region:instance); null when the database is off."
  value       = var.enable_database ? google_sql_database_instance.tenant[0].connection_name : null
}

output "database_url_secret" {
  description = "Secret Manager ID holding SHELBY_DATABASE_URL (the id only, never the value); null when the database is off."
  value       = var.enable_database ? google_secret_manager_secret.database_url[0].secret_id : null
}

output "custom_domain" {
  description = "Mapped custom domain (null if not set)."
  value       = length(google_cloud_run_domain_mapping.tenant) > 0 ? google_cloud_run_domain_mapping.tenant[0].name : null
}
