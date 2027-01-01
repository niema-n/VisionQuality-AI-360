terraform {
  required_providers {
    kubernetes = {
      source = "hashicorp/kubernetes"
    }
  }
}

locals {
  quota = {
    light = { cpu = "4", memory = "4Gi", pods = "20" }
    # aligned with the ResourceQuota patch of deploy/k8s/overlays/full (declared limits of the full profile, DEP.3B.1)
    full = { cpu = "32", memory = "12Gi", pods = "60" }
  }[var.profile]
}

resource "kubernetes_namespace_v1" "platform" {
  metadata {
    name = "vq360-platform"
    labels = {
      "app.kubernetes.io/part-of"                  = "visionquality-ai-360"
      "vq360/profile"                              = var.profile
      "vq360/assistant"                            = tostring(var.assistant)
      "pod-security.kubernetes.io/enforce"         = "restricted"
      "pod-security.kubernetes.io/enforce-version" = "latest"
    }
  }
}

resource "kubernetes_resource_quota_v1" "platform" {
  metadata {
    name      = "platform-quota"
    namespace = kubernetes_namespace_v1.platform.metadata[0].name
  }
  spec {
    hard = {
      "limits.cpu"    = local.quota.cpu
      "limits.memory" = local.quota.memory
      "pods"          = local.quota.pods
    }
  }
}

resource "kubernetes_limit_range_v1" "platform" {
  metadata {
    name      = "platform-defaults"
    namespace = kubernetes_namespace_v1.platform.metadata[0].name
  }
  spec {
    limit {
      type = "Container"
      default = {
        cpu    = "500m"
        memory = "256Mi"
      }
      default_request = {
        cpu    = "50m"
        memory = "64Mi"
      }
    }
  }
}
