terraform {
  required_version = "~> 1.17.0"

  required_providers {
    grafana = {
      source  = "grafana/grafana"
      version = "~> 5.3"
    }
  }

  # Cloudflare R2: the skip_* settings turn off the AWS-only calls R2 doesn't answer, and
  # there is no use_lockfile, as R2 didn't keep its lock. With endpoints unset, the endpoint
  # comes from AWS_ENDPOINT_URL_S3, the keys from AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY
  backend "s3" {
    bucket                      = "mieru-tfstate"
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

# Everything comes from the GRAFANA_* variables of the environment, which tf.sh passes on
provider "grafana" {}
