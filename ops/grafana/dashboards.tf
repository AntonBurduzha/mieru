resource "grafana_dashboard" "this" {
  for_each = toset(["server", "pipeline"])

  folder      = grafana_folder.mieru.uid
  config_json = file("${path.module}/dashboards/${each.key}.json")
  overwrite   = true
}
