# Disposable local perimeter (L16.3): a kind cluster, then the platform namespace with its quota. No cloud account,
# no remote state, no credential in the files. The application itself is deployed with kustomize (deploy/k8s).
module "cluster" {
  source       = "./modules/kind-cluster"
  cluster_name = var.cluster_name
  node_image   = var.node_image
}

provider "kubernetes" {
  host                   = module.cluster.endpoint
  client_certificate     = module.cluster.client_certificate
  client_key             = module.cluster.client_key
  cluster_ca_certificate = module.cluster.cluster_ca_certificate
}

module "platform" {
  source    = "./modules/platform-namespace"
  profile   = var.profile
  assistant = var.assistant
}
