variable "CI" {
  default = "false"
}

variable "SOURCE_COMMIT" {
  default = "unknown"
}

target "common" {
  context = "."
  dockerfile = "Dockerfile"
  cache-from = CI == "true" ? ["type=gha,scope=holon-coherence"] : []
  cache-to = CI == "true" ? ["type=gha,mode=max,scope=holon-coherence"] : []

  args = {
    SOURCE_COMMIT = SOURCE_COMMIT
  }

  labels = {
    "org.holon.source-commit" = SOURCE_COMMIT
  }
}

target "coherence" {
  inherits = ["common"]
  tags = [
    "holon-coherence:latest",
    "ghcr.io/holon-agentic-coder/holon-coherence:latest"
  ]
}

group "default" {
  targets = ["coherence"]
}
