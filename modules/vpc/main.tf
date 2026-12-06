resource "google_compute_network" "vpc_network" {
  project                 = var.project_id
  name                    = var.vpc_network
  auto_create_subnetworks = false
  mtu                     = 1460
}

resource "google_compute_subnetwork" "private_subnet" {
  name                     = var.vpc_subnet_name
  project                  = var.project_id
  ip_cidr_range            = var.vpc_subnet_ip_range
  region                   = var.region
  network                  = google_compute_network.vpc_network.id
  private_ip_google_access = true
  secondary_ip_range {
    range_name    = var.pods_secondary_range_name
    ip_cidr_range = var.pods_secondary_ip_cidr_range
  }
  secondary_ip_range {
    range_name    = var.services_secondary_range_name
    ip_cidr_range = var.services_secondary_ip_cidr_range
  }
}

resource "google_compute_firewall" "default" {
  name    = var.firewall_name
  project = var.project_id
  network = google_compute_network.vpc_network.name

  allow {
    protocol = "icmp"
  }

  allow {
    protocol = "tcp"
    ports    = ["22", "80", "8080", "443"]
  }
  source_ranges = ["35.235.240.0/20"]
  target_tags   = ["jumphost"]
}

resource "google_compute_firewall" "allow_cloud_run_to_classifier" {
  name          = "${var.vpc_network}-allow-classifier"
  project       = var.project_id
  network       = google_compute_network.vpc_network.name
  direction     = "INGRESS"
  source_ranges = [var.vpc_subnet_ip_range]

  allow {
    protocol = "tcp"
    ports    = ["5000"]
  }
}

resource "google_compute_router" "router" {
  name    = var.router_name
  project = var.project_id
  region  = var.region
  network = google_compute_network.vpc_network.id

  bgp {
    asn = 64514
  }
}

resource "google_compute_router_nat" "nat" {
  name                               = var.nat_name
  project                            = var.project_id
  router                             = google_compute_router.router.name
  region                             = google_compute_router.router.region
  nat_ip_allocate_option             = "AUTO_ONLY"
  source_subnetwork_ip_ranges_to_nat = "ALL_SUBNETWORKS_ALL_IP_RANGES"

  enable_dynamic_port_allocation = true
  min_ports_per_vm               = 64
  max_ports_per_vm               = 4096

  auto_network_tier = "STANDARD"


  log_config {
    enable = true
    filter = "ERRORS_ONLY"
  }
}