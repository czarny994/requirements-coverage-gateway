terraform {
  required_version = ">= 1.5.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.5"
    }
  }
}

provider "google" {
  project = ""
  region  = "us-central1"
  zone    = "us-central1-a"

  default_labels = {
    environment = "dev"
    managed_by  = "terraform"
  }
}
