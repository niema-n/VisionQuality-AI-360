terraform {
  required_version = ">= 1.9.0, < 2.0.0"
  required_providers {
    kind = {
      source  = "tehcyx/kind"
      version = "= 0.13.0"
    }
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "= 3.6.0"
    }
  }
}
