# environments/terragrunt.hcl
locals {
  // ----------------- General -----------------
  project_id = ""
  region     = "us-central1"
  // ----------------- VPC -----------------
  vpc                 = "paop-vpc"
  vpc_subnet_name     = "paop-subnet"
  vpc_subnet_ip_range = "10.100.0.0/24"
  network_tags        = ["jumphost"]
  nat_name            = "paop-nat"
  router_name         = "paop-router"
  // ----------------- GKE -----------------
  gke_cluster = "gke-paoplatform-cluster"
  // --- IP Ranges Pods ---
  ip_range_pods      = "gke-pods-range"
  ip_range_pods_cidr = "192.168.10.0/24"
  // --- IP Ranges Services ---
  ip_range_services      = "gke-services-range"
  ip_range_services_cidr = "192.168.20.0/24"
  // ---- GSA -----
  sa_name              = "gsa-models-worker"
  kubernetes_sa_name   = "modelsworker"
  kubernetes_namespace = "dpc"
  bucket_name          = "models-bucket-paoplatform"
  storage_class        = "REGIONAL"
  // ----------------- Registry -----------------
  repository_id         = "private-repository-paoplatform"
  repository_id_gateway = "private-repository-paoplatform-gateway"
  image_tag             = "${local.region}-docker.pkg.dev/${local.project_id}/${local.repository_id_gateway}/aigateway:latest"
  description           = "example docker repository"
  format                = "DOCKER"
}

generate "provider" {
  path      = "provider.tf"
  if_exists = "overwrite_terragrunt"
  contents  = <<EOF
provider "google" {
  project = "${local.project_id}"
  region  = "${local.region}"
}
EOF
}

remote_state {
  backend = "gcs"

  generate = {
    path      = "backend.tf"
    if_exists = "overwrite_terragrunt"
  }

  config = {
    bucket   = "paoplatform-tfstate"
    prefix   = "dev/${path_relative_to_include()}"
    project  = "${local.project_id}"
    location = "${local.region}"
  }
}
