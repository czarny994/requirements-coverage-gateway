locals {
  root = read_terragrunt_config(find_in_parent_folders("root.hcl"))
}

include "root" {
  path = find_in_parent_folders("root.hcl")
}

terraform {
  source = "../../../modules/vpc"
}

inputs = {
  project_id                       = local.root.locals.project_id
  vpc_network                      = local.root.locals.vpc
  vpc_subnet_name                  = local.root.locals.vpc_subnet_name
  region                           = local.root.locals.region
  vpc_subnet_ip_range              = local.root.locals.vpc_subnet_ip_range
  pods_secondary_range_name        = local.root.locals.ip_range_pods
  services_secondary_range_name    = local.root.locals.ip_range_services
  pods_secondary_ip_cidr_range     = local.root.locals.ip_range_pods_cidr
  services_secondary_ip_cidr_range = local.root.locals.ip_range_services_cidr
  router_name                      = local.root.locals.router_name
  nat_name                         = local.root.locals.nat_name
}