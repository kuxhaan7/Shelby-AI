# Terraform state lives in a GCS bucket, so every computer (or CI) works from the
# same copy and it isn't lost with a laptop.
#
# The bucket name contains the project id, so it isn't written here. Give it once
# per computer when initialising:
#
#   terraform init -backend-config="bucket=shelby-tfstate-<your-project-id>"
#
# Moving from local state (first time only): run the same command with
# -migrate-state added and answer "yes". Terraform copies the local
# terraform.tfstate into the bucket. Once `terraform plan` shows no changes,
# the local terraform.tfstate and .backup files can be deleted.
#
# Brand-new project: the bucket is created by the first apply (see main.tf), so
# that apply has to run with this block commented out, then migrate as above.

terraform {
  backend "gcs" {
    prefix = "shelby"
  }
}
