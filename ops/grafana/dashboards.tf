# The Server dashboard: disk, host memory, each container's memory against its limit, the
# backups' age and the containers' logs. Edited as JSON: change it in Grafana, export it
# (Share > Export, without "Export for sharing externally"), and replace dashboards/server.json
resource "grafana_dashboard" "server" {
  folder      = grafana_folder.mieru.uid
  config_json = file("${path.module}/dashboards/server.json")
  overwrite   = true
}
