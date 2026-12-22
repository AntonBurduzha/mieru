# Grafana Cloud's API, not the stack's: GRAFANA_CLOUD_ACCESS_POLICY_TOKEN from the environment
provider "grafana" {
  alias = "cloud"
}

data "grafana_cloud_stack" "main" {
  provider = grafana.cloud
  slug     = var.stack_name
}

resource "grafana_frontend_o11y_app" "mieru" {
  provider = grafana.cloud
  stack_id = data.grafana_cloud_stack.main.id
  name     = "mieru-web"
  # https://localhost: the prod stack rehearsed on the Mac
  allowed_origins      = ["https://${var.domain}", "https://localhost"]
  extra_log_attributes = {}
  # No country from the dashboard user's IP
  settings = {
    "geolocation.enabled" = "0"
  }
}

# Not sensitive: every browser sees it
output "faro_collector_url" {
  value = grafana_frontend_o11y_app.mieru.collector_endpoint
}
