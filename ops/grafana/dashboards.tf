resource "grafana_dashboard" "server" {
  folder      = grafana_folder.mieru.uid
  config_json = file("${path.module}/dashboards/server.json")
  overwrite   = true
}

resource "grafana_dashboard" "pipeline" {
  folder      = grafana_folder.mieru.uid
  config_json = file("${path.module}/dashboards/pipeline.json")
  overwrite   = true
}
