variable "domain" {
  description = "The dashboard's domain, MIERU_DOMAIN on the server; ingest is in.<domain>"
  type        = string
}

variable "alert_email" {
  description = "Where alerts go. A free stack emails only its own users, so the developer's Grafana login"
  type        = string
  # Plans run in CI, and the logs of a public repository are public
  sensitive = true
}

variable "stack_name" {
  description = "The Grafana Cloud stack's name, <stack> in https://<stack>.grafana.net"
  type        = string
}
