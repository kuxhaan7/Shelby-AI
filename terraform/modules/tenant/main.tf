locals {
  # Every resource this module creates is prefixed with the tenant_id, so a
  # look at the GCP console makes it obvious which tenant owns what. Isolation
  # at the naming layer is a cheap defense-in-depth on top of the IAM boundaries.
  name_prefix = "shelby-${var.tenant_id}"

  # Google sends people back here after login. It must match, character for character, a
  # redirect URI on the OAuth client in the Google Cloud console.
  # Use public_url when set (needed while the custom domain isn't serving yet).
  site_url     = var.public_url != "" ? trimsuffix(var.public_url, "/") : (var.custom_domain != "" ? "https://${var.custom_domain}" : "")
  redirect_uri = local.site_url != "" ? "${local.site_url}/auth/callback" : ""
}

# ── Runtime service account (per tenant) ────────────────────────────────────
resource "google_service_account" "tenant" {
  account_id   = "${local.name_prefix}-runtime"
  display_name = "Shelby runtime — tenant ${var.tenant_id}"
}

# ── Data bucket (per tenant) ────────────────────────────────────────────────
# Mounted at /data inside the container via gcsfuse. Memory, learned skills
# and webhooks for this tenant all live here.
resource "google_storage_bucket" "data" {
  name                        = "shelby-data-${var.tenant_id}-${var.project_id}"
  location                    = var.region
  force_destroy               = false
  uniform_bucket_level_access = true
}

# Bucket-scoped IAM. Tenant A's SA can only touch tenant A's bucket. Cross-tenant
# reads are impossible without another explicit grant — the exact isolation
# story an enterprise customer wants to hear.
resource "google_storage_bucket_iam_member" "data_access" {
  bucket = google_storage_bucket.data.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.tenant.email}"
}

# ── Secret Manager (per tenant) ─────────────────────────────────────────────
# Secret IDs are namespaced: acme_ANTHROPIC_API_KEY, initech_ANTHROPIC_API_KEY.
# A tenant's runtime SA only has secretAccessor on its own namespaced set, so
# there's no way for tenant A's container to pull tenant B's Anthropic key
# even if it tries the exact secret name.
resource "google_secret_manager_secret" "tenant" {
  for_each  = var.managed_secrets
  secret_id = "${var.tenant_id}_${each.value}"

  replication {
    auto {}
  }

  labels = {
    tenant = var.tenant_id
  }
}

# Placeholder version so Cloud Run's `latest` reference resolves on the first
# apply. Real values overwrite via `gcloud secrets versions add` (or the
# migrate_secrets.sh script if you're moving from a single-tenant deploy).
resource "google_secret_manager_secret_version" "placeholder" {
  for_each    = var.managed_secrets
  secret      = google_secret_manager_secret.tenant[each.value].id
  secret_data = "REPLACE_ME"

  lifecycle {
    ignore_changes = [secret_data]
  }
}

resource "google_secret_manager_secret_iam_member" "tenant_access" {
  for_each  = var.managed_secrets
  secret_id = google_secret_manager_secret.tenant[each.value].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.tenant.email}"
}

# ── Optional Cloud SQL Postgres (per tenant) ────────────────────────────────
# Off unless enable_database = true. Reached only through the Cloud Run Cloud SQL
# connection (unix socket under /cloudsql): there are no authorized networks and no
# private network, so nothing on the internet can open a database connection.
# The password and the assembled connection URL are written to Secret Manager and
# injected as secrets; they also land in the remote Terraform state (the state bucket
# is access controlled), as does any value Terraform itself creates.
resource "google_sql_database_instance" "tenant" {
  count = var.enable_database ? 1 : 0

  name             = "${local.name_prefix}-db"
  region           = var.region
  database_version = "POSTGRES_16"

  # A destroy of the instance errors out while this is on. It protects the instance
  # only: the database and user below are ABANDONED (left in place) when removed.
  deletion_protection = true

  settings {
    tier              = var.database_tier
    edition           = "ENTERPRISE"
    availability_type = "ZONAL"

    deletion_protection_enabled = true

    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = true
    }

    ip_configuration {
      # A public address is what the Cloud Run connector uses; with no
      # authorized_networks nobody can connect to it directly.
      ipv4_enabled = true
    }

    user_labels = {
      tenant = var.tenant_id
    }
  }
}

resource "google_sql_database" "tenant" {
  count = var.enable_database ? 1 : 0

  name     = "kushestates"
  instance = google_sql_database_instance.tenant[0].name

  # The default (DELETE) would run DROP DATABASE when this is removed from Terraform,
  # before the protected instance refuses to go. ABANDON leaves the data in place.
  deletion_policy = "ABANDON"
}

resource "random_password" "database" {
  count = var.enable_database ? 1 : 0

  length  = 32
  special = false # letters and digits only, so it needs no URL-escaping
}

resource "google_sql_user" "tenant" {
  count = var.enable_database ? 1 : 0

  name     = "kushestates"
  instance = google_sql_database_instance.tenant[0].name
  password = random_password.database[0].result

  # Leave the role in place when removed from Terraform, like the database.
  deletion_policy = "ABANDON"
}

# Project-level, unlike the resource-scoped bindings elsewhere in this module: Cloud SQL
# has no instance-level IAM policy. An IAM condition could narrow it to this instance later.
resource "google_project_iam_member" "cloudsql_client" {
  count = var.enable_database ? 1 : 0

  project = var.project_id
  role    = "roles/cloudsql.client"
  member  = "serviceAccount:${google_service_account.tenant.email}"
}

# The password on its own (handy for debugging), and the full SQLAlchemy URL that
# the app reads as SHELBY_DATABASE_URL.
resource "google_secret_manager_secret" "database_password" {
  count     = var.enable_database ? 1 : 0
  secret_id = "${var.tenant_id}_KUSHESTATES_DB_PASSWORD"

  replication {
    auto {}
  }

  labels = {
    tenant = var.tenant_id
  }
}

resource "google_secret_manager_secret_version" "database_password" {
  count       = var.enable_database ? 1 : 0
  secret      = google_secret_manager_secret.database_password[0].id
  secret_data = random_password.database[0].result
}

resource "google_secret_manager_secret" "database_url" {
  count     = var.enable_database ? 1 : 0
  secret_id = "${var.tenant_id}_SHELBY_DATABASE_URL"

  replication {
    auto {}
  }

  labels = {
    tenant = var.tenant_id
  }
}

resource "google_secret_manager_secret_version" "database_url" {
  count  = var.enable_database ? 1 : 0
  secret = google_secret_manager_secret.database_url[0].id
  secret_data = format(
    "postgresql+psycopg://%s:%s@/%s?host=/cloudsql/%s",
    google_sql_user.tenant[0].name,
    random_password.database[0].result,
    google_sql_database.tenant[0].name,
    google_sql_database_instance.tenant[0].connection_name,
  )
}

resource "google_secret_manager_secret_iam_member" "database_url_access" {
  count     = var.enable_database ? 1 : 0
  secret_id = google_secret_manager_secret.database_url[0].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.tenant.email}"
}

# ── Cloud Run service (per tenant) ──────────────────────────────────────────
resource "google_cloud_run_v2_service" "tenant" {
  name     = local.name_prefix
  location = var.region

  template {
    service_account = google_service_account.tenant.email

    scaling {
      min_instance_count = var.min_instances
      max_instance_count = 2
    }

    labels = {
      tenant = var.tenant_id
    }

    containers {
      image = var.image

      ports {
        container_port = 8000
      }

      resources {
        limits = {
          cpu    = "1"
          memory = var.memory
        }
        # false keeps the CPU on between requests, so scheduled jobs run on time.
        cpu_idle = !var.cpu_always_on
      }

      env {
        name  = "SHELBY_MODEL"
        value = var.shelby_model
      }

      env {
        name  = "SHELBY_DATA_DIR"
        value = "/data"
      }

      # Tells Shelby which tenant it's serving. Read at startup and included
      # in structured logs / audit records; groundwork for Phase 4's per-tenant
      # data-access policies.
      env {
        name  = "SHELBY_TENANT_ID"
        value = var.tenant_id
      }

      # Cloud Run's proxy adds the visitor's real address to X-Forwarded-For; the rate limit
      # reads that entry instead of the proxy's own address (see shelby/guardrails.py).
      env {
        name  = "SHELBY_TRUSTED_PROXY_HOPS"
        value = "1"
      }

      env {
        name  = "SHELBY_OWNER_EMAILS"
        value = var.owner_emails
      }

      env {
        name  = "SHELBY_VIEWER_EMAILS"
        value = var.viewer_emails
      }

      dynamic "env" {
        for_each = local.redirect_uri != "" ? [local.redirect_uri] : []
        content {
          name  = "GOOGLE_REDIRECT_URI"
          value = env.value
        }
      }

      dynamic "env" {
        for_each = var.google_site_verification != "" ? [var.google_site_verification] : []
        content {
          name  = "GOOGLE_SITE_VERIFICATION"
          value = env.value
        }
      }

      # Namespaced secrets → unprefixed env var names inside the container.
      # Shelby still reads ANTHROPIC_API_KEY; only the Secret Manager slot
      # underneath is per-tenant.
      dynamic "env" {
        for_each = var.managed_secrets
        content {
          name = env.value
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.tenant[env.value].secret_id
              version = "latest"
            }
          }
        }
      }

      # The database URL (password inside) comes from Secret Manager, never plain config.
      dynamic "env" {
        for_each = var.enable_database ? [1] : []
        content {
          name = "SHELBY_DATABASE_URL"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.database_url[0].secret_id
              version = google_secret_manager_secret_version.database_url[0].version
            }
          }
        }
      }

      volume_mounts {
        name       = "data"
        mount_path = "/data"
      }

      dynamic "volume_mounts" {
        for_each = var.enable_database ? [1] : []
        content {
          name       = "cloudsql"
          mount_path = "/cloudsql"
        }
      }
    }

    volumes {
      name = "data"
      gcs {
        bucket    = google_storage_bucket.data.name
        read_only = false
      }
    }

    dynamic "volumes" {
      for_each = var.enable_database ? [1] : []
      content {
        name = "cloudsql"
        cloud_sql_instance {
          instances = [google_sql_database_instance.tenant[0].connection_name]
        }
      }
    }
  }

  depends_on = [
    google_secret_manager_secret_iam_member.tenant_access,
    google_secret_manager_secret_version.placeholder,
    google_storage_bucket_iam_member.data_access,
    google_secret_manager_secret_iam_member.database_url_access,
    google_project_iam_member.cloudsql_client,
  ]
}

# Public invoker so the web UI is reachable in a browser. Enterprise deploys
# would remove this and put an identity-aware proxy in front per tenant.
resource "google_cloud_run_v2_service_iam_member" "public" {
  name     = google_cloud_run_v2_service.tenant.name
  location = google_cloud_run_v2_service.tenant.location
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# ── Optional custom domain (per tenant) ─────────────────────────────────────
resource "google_cloud_run_domain_mapping" "tenant" {
  count = var.custom_domain != "" ? 1 : 0

  name     = var.custom_domain
  location = var.region

  metadata {
    namespace = var.project_id
  }

  spec {
    route_name = google_cloud_run_v2_service.tenant.name
  }
}
