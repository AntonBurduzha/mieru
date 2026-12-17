# Every alert, the server rules below and the Synthetic Monitoring check alerts, goes
# by email to one address

# The contact point. grafana_contact_point is deprecated in provider 5.3 (its API goes in
# Grafana 14), but the receiver resource that replaces it needs Grafana 13.4, and the
# stack runs an older one. ops/README.md "Before the first apply" gives the switch
resource "grafana_contact_point" "email" {
  name = "Mieru email"
  email {
    addresses = [var.alert_email]
  }
}

# The provider owns the stack's whole notification tree, so there is exactly one policy:
# the root, which sends everything to the email. One email per rule, and again every 4 h
# while it fires; a resolved one when it stops
resource "grafana_notification_policy" "root" {
  contact_point   = grafana_contact_point.email.name
  group_by        = ["grafana_folder", "alertname"]
  group_wait      = "30s"
  group_interval  = "5m"
  repeat_interval = "4h"
}

resource "grafana_folder" "mieru" {
  title = "Mieru"
  uid   = "mieru"
}

# The stack's own Prometheus (Mimir), where Alloy's metrics land
data "grafana_data_source" "prom" {
  name = "grafanacloud-${var.stack_name}-prom"
}

locals {
  hour = 3600

  # The server's rules, from Alloy's metrics (ops/README.md "Monitoring" lists them).
  # Each fires when its query's value is <op> <threshold> for <pending>
  server_rules = {
    "Disk over 70%" = {
      expr      = "100 * (1 - node_filesystem_avail_bytes{env=\"prod\", mountpoint=\"/\"} / node_filesystem_size_bytes{env=\"prod\", mountpoint=\"/\"})"
      op        = "gt"
      threshold = 70
      pending   = "10m"
      no_data   = "NoData"
      summary   = "The root disk is {{ humanize $values.A.Value }}% full"
    }
    "Host memory under 10%" = {
      expr      = "node_memory_MemAvailable_bytes{env=\"prod\"} / node_memory_MemTotal_bytes{env=\"prod\"}"
      op        = "lt"
      threshold = 0.1
      pending   = "10m"
      no_data   = "NoData"
      summary   = "{{ humanizePercentage $values.A.Value }} of the host's memory is available"
    }
    "Container near its memory limit" = {
      expr      = "max by (container) (container_memory_working_set_bytes{env=\"prod\"}) / max by (container) (container_spec_memory_limit_bytes{env=\"prod\"} > 0)"
      op        = "gt"
      threshold = 0.9
      pending   = "10m"
      no_data   = "NoData"
      summary   = "{{ $labels.container }} uses {{ humanizePercentage $values.A.Value }} of its memory limit"
    }
    # A backup that never wrote its metric has no series at all: no data alerts too. The
    # last hour's max rides over a shorter gap in Alloy's sends, which "Alloy silent"
    # reports; after an hour without them, these fire too
    "Postgres backup stale" = {
      expr      = "time() - max(max_over_time(mieru_backup_last_success_timestamp_seconds{env=\"prod\", kind=\"postgres\"}[1h]))"
      op        = "gt"
      threshold = 26 * local.hour
      pending   = "0s"
      no_data   = "Alerting"
      summary   = "The last Postgres backup succeeded {{ humanizeDuration $values.A.Value }} ago (nightly; ops/README.md section 16)"
    }
    "ClickHouse backup stale" = {
      expr      = "time() - max(max_over_time(mieru_backup_last_success_timestamp_seconds{env=\"prod\", kind=\"clickhouse\"}[1h]))"
      op        = "gt"
      threshold = 8 * 24 * local.hour
      pending   = "0s"
      no_data   = "Alerting"
      summary   = "The last ClickHouse backup succeeded {{ humanizeDuration $values.A.Value }} ago (weekly; ops/README.md section 16)"
    }
    # absent() is 1 when no host metric came in the last 5 min, and no data otherwise
    "Alloy silent" = {
      expr      = "absent(node_memory_MemTotal_bytes{env=\"prod\"})"
      op        = "gt"
      threshold = 0
      pending   = "10m"
      no_data   = "OK"
      summary   = "No metric from the server's Alloy: the container, the server or the token is down"
    }
  }
}

resource "grafana_rule_group" "server" {
  name             = "Server"
  folder_uid       = grafana_folder.mieru.uid
  interval_seconds = 60

  dynamic "rule" {
    for_each = local.server_rules
    content {
      name           = rule.key
      condition      = "C"
      for            = rule.value.pending
      no_data_state  = rule.value.no_data
      exec_err_state = "Alerting"
      annotations = {
        summary = rule.value.summary
      }

      # A: the query, instant, over the last 10 min
      data {
        ref_id         = "A"
        datasource_uid = data.grafana_data_source.prom.uid
        relative_time_range {
          from = 600
          to   = 0
        }
        model = jsonencode({
          refId         = "A"
          expr          = rule.value.expr
          instant       = true
          range         = false
          intervalMs    = 1000
          maxDataPoints = 43200
        })
      }

      # C: the threshold on A, a server-side expression
      data {
        ref_id         = "C"
        datasource_uid = "-100"
        relative_time_range {
          from = 0
          to   = 0
        }
        model = jsonencode({
          refId      = "C"
          type       = "threshold"
          expression = "A"
          datasource = { type = "__expr__", uid = "-100" }
          conditions = [{
            evaluator = { type = rule.value.op, params = [rule.value.threshold] }
          }]
        })
      }
    }
  }
}
