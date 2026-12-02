# Credentials are NOT configured here. `bws run` (Bitwarden Secrets Manager
# CLI) injects them as environment variables that the provider reads:
#   UNIFI_API      e.g. https://192.168.1.1   (no /api suffix)
#   UNIFI_API_KEY  Control Plane > Integrations > API key (Network 9.0.108+)
# Optional: UNIFI_INSECURE=true if the console uses its self-signed cert.
provider "unifi" {
  site             = var.site
  http_max_retries = 3
}
