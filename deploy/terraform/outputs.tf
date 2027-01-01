output "kubeconfig_context" {
  description = "kubectl context of the cluster."
  value       = "kind-${var.cluster_name}"
}

output "platform_namespace" {
  description = "Namespace owned by Terraform (quota and defaults)."
  value       = module.platform.namespace
}
