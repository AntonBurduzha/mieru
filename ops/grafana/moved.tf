moved {
  from = grafana_rule_group.server
  to   = grafana_rule_group.prom["server"]
}

moved {
  from = grafana_rule_group.pipeline
  to   = grafana_rule_group.prom["pipeline"]
}

moved {
  from = grafana_dashboard.server
  to   = grafana_dashboard.this["server"]
}

moved {
  from = grafana_dashboard.pipeline
  to   = grafana_dashboard.this["pipeline"]
}
