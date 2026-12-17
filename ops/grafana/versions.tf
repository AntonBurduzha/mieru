# The Grafana Cloud side of monitoring as code: alerting, Synthetic Monitoring and the
# Server dashboard (decision 80, ops/README.md "Monitoring"). Run it through ./tf.sh.

terraform {
  required_version = "~> 1.17.0"

  required_providers {
    grafana = {
      source  = "grafana/grafana"
      version = "~> 5.3"
    }
  }

  # The state lives in its own Cloudflare R2 bucket, through R2's S3 API. The account's
  # endpoint and the bucket come from the gitignored backend.hcl (backend.hcl.example),
  # the keys from AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY. The skip_* settings turn
  # off the AWS-only calls R2 doesn't answer. No use_lockfile: R2 didn't keep its lock
  # (ops/README.md "The state lock")
  backend "s3" {
    key                         = "grafana/terraform.tfstate"
    region                      = "auto"
    use_path_style              = true
    skip_credentials_validation = true
    skip_metadata_api_check     = true
    skip_region_validation      = true
    skip_requesting_account_id  = true
    skip_s3_checksum            = true
  }
}

# Everything comes from the environment, which tf.sh passes on: GRAFANA_URL (the stack's
# https://<stack>.grafana.net), GRAFANA_AUTH (a service account token of the stack),
# GRAFANA_SM_URL and GRAFANA_SM_ACCESS_TOKEN (Synthetics > Config)
provider "grafana" {}
