variable "project_id" {
  description = "GCP project ID Shelby lives in."
  type        = string
}

variable "region" {
  description = "GCP region for Cloud Run, Artifact Registry, and every tenant's data bucket."
  type        = string
  default     = "us-central1"
}

# ── Tenants ─────────────────────────────────────────────────────────────────
# The list of tenant ids that get a Shelby stack. Add an entry, apply, and a
# fully isolated deploy (Cloud Run service, GCS bucket, namespaced secrets,
# runtime SA) appears. Drop an entry to tear one down.
#
# Defaults to a single tenant named "default" so a fresh apply behaves like
# the old single-tenant setup — just under a namespaced resource name.
variable "tenants" {
  description = "List of tenant ids. One Shelby stack per entry."
  type        = list(string)
  default     = ["default"]

  validation {
    condition     = length(var.tenants) > 0
    error_message = "At least one tenant is required."
  }
}

# ── Shared image & model config ─────────────────────────────────────────────
# Every tenant runs the same container image and defaults to the same model.
# You can pin per-tenant models later by widening this into a map if a
# customer wants Opus while another wants Haiku.

variable "image" {
  description = <<-EOT
    Container image every tenant's Cloud Run service runs. On the first apply
    leave this as the default hello image so services come up green. Then
    build and push Shelby to Artifact Registry and rerun with the real tag.
  EOT
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
}

variable "shelby_model" {
  description = "Anthropic model id Shelby defaults to (all tenants)."
  type        = string
  default     = "claude-sonnet-5-5" # must be in shelby/llm.py's price list, or spend is recorded as $0 and the spend cap never trips
}

# ── Login and uptime ────────────────────────────────────────────────────────

variable "owner_emails" {
  description = "Comma-separated Google accounts that sign in as the owner (full access)."
  type        = string
  default     = ""
}

variable "viewer_emails" {
  description = "Comma-separated Google accounts that sign in as viewers (e.g. interviewers)."
  type        = string
  default     = ""
}

variable "min_instances" {
  description = "Copies of Shelby kept running with no traffic. 1 = always warm (no slow first visit) but billed around the clock; 0 = free when idle, slow first visit."
  type        = number
  default     = 1
}

variable "memory" {
  description = "Memory per Cloud Run instance. The two search models plus PyTorch need more than 1Gi."
  type        = string
  default     = "2Gi"
}

variable "cpu_always_on" {
  description = "Keep the CPU on between requests. Needed for scheduled jobs to run on time (Cloud Run otherwise pauses the CPU when no request is in flight), but it is billed all the time."
  type        = bool
  default     = false
}

# ── Optional production database (Cloud SQL) ────────────────────────────────

variable "enable_database" {
  description = "Create a Cloud SQL for PostgreSQL 16 instance per tenant for KushEstates and wire it into Cloud Run. Off by default: it is a billed resource."
  type        = bool
  default     = false
}

variable "database_tier" {
  description = "Cloud SQL machine tier. db-f1-micro is the smallest shared-core tier; check current pricing."
  type        = string
  default     = "db-f1-micro"
}

# ── Secrets contract ────────────────────────────────────────────────────────
# Names Cloud Run mounts as env vars inside every tenant's container. Actual
# Secret Manager IDs are namespaced per tenant (acme_ANTHROPIC_API_KEY etc.)
# so a tenant can never read another tenant's key.

variable "managed_secrets" {
  description = "Env var names Cloud Run mounts from Secret Manager, per tenant. Actual secret IDs are namespaced with the tenant id."
  type        = set(string)
  default = [
    "ANTHROPIC_API_KEY",
    "ELEVENLABS_API_KEY",
    "ELEVENLABS_VOICE_ID",
    "TAVILY_API_KEY",
    "LANGSMITH_API_KEY",
    "LANGSMITH_PROJECT",
    "LANGSMITH_ENDPOINT",
    "LANGSMITH_TRACING",
    # Google login and owner access. Until you add real values these hold REPLACE_ME,
    # which Shelby treats as "not set" (login stays off, the owner token never works).
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "SHELBY_SESSION_SECRET",
    "SHELBY_OWNER_TOKEN",
    # KushEstates address suggestions and checks (Google Places + Geocoding). Off while it holds REPLACE_ME.
    "GOOGLE_MAPS_API_KEY",
  ]
}

# ── Per-tenant optional overrides ───────────────────────────────────────────
# Maps keyed by tenant_id. Only tenants named here get a custom domain / a
# verification code; everyone else falls back to the raw Cloud Run URL and
# no meta tag.

variable "custom_domains" {
  description = <<-EOT
    Custom domain per tenant, e.g. { acme = "acme.shelby.is-a.dev" }. A tenant
    with no entry doesn't get a domain mapping. Each domain still needs its
    CNAME record and Search Console verification before it works.
  EOT
  type        = map(string)
  default     = {}
}

variable "public_urls" {
  description = "Per tenant, the address people open Shelby at (login returns there). Overrides the custom domain."
  type        = map(string)
  default     = {}
}

variable "google_site_verifications" {
  description = "Google Search Console verification codes per tenant, keyed by tenant id."
  type        = map(string)
  default     = {}
}
