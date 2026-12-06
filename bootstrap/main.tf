# bootstrap/main.tf

resource "google_storage_bucket" "tf_state" {
  name                        = "paoplatform-tfstate"
  location                    = "US-CENTRAL1"
  storage_class               = "STANDARD"
  force_destroy               = false
  public_access_prevention    = "enforced"
  uniform_bucket_level_access = true

  versioning {
    enabled = true
  }
}

output "state_bucket_name" {
  value       = google_storage_bucket.tf_state.name
  description = "Bucket name for  backend.tf"
}