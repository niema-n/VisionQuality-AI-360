variable "cluster_name" {
  description = "Name of the disposable kind cluster."
  type        = string
  default     = "vq360"
}

variable "node_image" {
  description = "kindest/node image, pinned by digest."
  type        = string
  default     = "kindest/node:v1.37.0@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5"
}

variable "profile" {
  description = "Platform profile this cluster is sized for (informational label and quota): light or full."
  type        = string
  default     = "light"
  validation {
    condition     = contains(["light", "full"], var.profile)
    error_message = "profile must be light or full."
  }
}

variable "assistant" {
  description = "Label only: the optional assistant backend (host Ollama, overlay full-assistant) is intended."
  type        = bool
  default     = false
}
