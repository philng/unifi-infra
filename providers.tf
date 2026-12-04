# Credentials are NOT configured here. `bws run` (Bitwarden Secrets Manager
# CLI) injects them as environment variables that the provider reads:
#   UNIFI_API      e.g. https://192.168.1.1   (no /api suffix)
#   UNIFI_API_KEY  Control Plane > Integrations > API key (Network 9.0.108+)
#   or, when the console offers no API keys, a local-only admin (no 2FA):
#   UNIFI_USERNAME / UNIFI_PASSWORD   (set only one method, never both)
# Optional: UNIFI_INSECURE=true if the console uses its self-signed cert.
provider "unifi" {
  site             = var.site
  http_max_retries = 3
}
