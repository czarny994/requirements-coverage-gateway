variable "project_id" {
  description = "The project ID to deploy resources into."
  type        = string
}

variable "vpc_subnet_name" {
  description = "The name of the VPC subnet to create."
  type        = string
  default     = "vpc-subnet"
}

variable "region" {
  description = "The region to deploy resources into."
  type        = string
}

variable "vpc_network" {
  description = "The name of the VPC network to create."
  type        = string
  default     = "vpc-network"
}

variable "vpc_subnet_ip_range" {
  description = "The IP range for the VPC subnet."
  type        = string
  default     = "10.100.0.0/24"
}

variable "pods_secondary_range_name" {
  description = "The secondary IP range name for GKE pods."
  type        = string
}

variable "services_secondary_range_name" {
  description = "The secondary IP range name for GKE services."
  type        = string
}

variable "pods_secondary_ip_cidr_range" {
  description = "The secondary IP CIDR range for GKE pods."
  type        = string
}

variable "services_secondary_ip_cidr_range" {
  description = "The secondary IP CIDR range for GKE services."
  type        = string
}

variable "firewall_name" {
  description = "The name of the firewall rule to create."
  type        = string
  default     = "test-firewall"
}

variable "router_name" {
  description = "The name of the Cloud Router to create."
  type        = string
  default     = "test-router"
}

variable "nat_name" {
  description = "The name of the Cloud NAT to create."
  type        = string
  default     = "test-nat"
}