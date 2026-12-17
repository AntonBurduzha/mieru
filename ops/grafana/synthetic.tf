# Synthetic Monitoring: Grafana's probes call the server from outside, so a server that is
# down, or whose Alloy is down, still alerts

# Every public probe, by name. The names change rarely; list them with
#   echo 'sort(keys(data.grafana_synthetic_monitoring_probes.main.probes))' | ./tf.sh console -plan
data "grafana_synthetic_monitoring_probes" "main" {}

locals {
  # Three probes in the EU, near the server
  probe_names = ["Frankfurt", "London", "Paris"]
  probes      = data.grafana_synthetic_monitoring_probes.main.probes
  probe_ids   = [for name in local.probe_names : local.probes[name] if contains(keys(local.probes), name)]

  # The free tier runs 100k checks a month: 3 checks x 3 probes every 5 min is about 78k
  frequency_ms = 5 * 60 * 1000

  checks = {
    # Caddy, TLS and the web app's files
    dashboard = { target = "https://${var.domain}/", tls_alert = true, body = null }
    # Caddy, TLS and both ingest replicas
    ingest = { target = "https://in.${var.domain}/health", tls_alert = true, body = null }
    # The api, Redis and the stream's age: 503 when the writer is behind (decision 81). The
    # body must be the api's JSON: with the path missing from Caddy's @api matcher, the web
    # app's index.html would answer 200 too
    pipeline = {
      target    = "https://${var.domain}/health/pipeline"
      tls_alert = false
      body      = ["\"status\":\"ok\""]
    }
  }
}

# A wrong name in probe_names is left out of the checks above, so a plan still runs (and
# console -plan can list the names); this warning names the probes that exist
check "probe_names" {
  assert {
    condition     = length(local.probe_ids) == length(local.probe_names)
    error_message = "A name in local.probe_names is not a probe. The probes: ${join(", ", sort(keys(local.probes)))}"
  }
}

resource "grafana_synthetic_monitoring_check" "http" {
  for_each = local.checks

  job       = "mieru-${each.key}"
  target    = each.value.target
  enabled   = true
  frequency = local.frequency_ms
  timeout   = 5000
  probes    = local.probe_ids
  labels    = {}

  settings {
    http {
      method             = "GET"
      ip_version         = "V4" # the server has no AAAA record (ops/README.md section 4)
      fail_if_not_ssl    = true
      valid_status_codes = [200]
      # Each regexp must match the body, or the run fails; null where any 200 will do
      fail_if_body_not_matches_regexp = each.value.body
    }
  }
}

# Grafana-managed rules (label namespace=synthetic_monitoring), sent by the policy in
# alerting.tf. A check runs every 5 min, so the window holds 3 runs of each probe; more
# than one failed run in it alerts. The certificate alert is on the two domains only: the
# pipeline check shares the dashboard's certificate
resource "grafana_synthetic_monitoring_check_alerts" "http" {
  for_each = local.checks

  check_id = grafana_synthetic_monitoring_check.http[each.key].id
  alerts = concat(
    [{
      name        = "ProbeFailedExecutionsTooHigh"
      threshold   = 1
      period      = "15m"
      runbook_url = ""
    }],
    each.value.tls_alert ? [{
      name        = "TLSTargetCertificateCloseToExpiring"
      threshold   = 14
      period      = ""
      runbook_url = ""
    }] : [],
  )
}
