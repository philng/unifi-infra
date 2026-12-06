# ---------------------------------------------------------------------------
# Intrusion prevention (CyberSecure → Protection in the UniFi app).
#
# Mode "ips" blocks matches; "ids" only logs them; "disabled" turns IPS off.
# It covers every network,
# Default included. The categories are the real-threat ones (malware, botnet
# control, exploits, scanners, known-bad hosts). Left out are the noisy ones
# that mostly flag normal home traffic: policy/info/hunting/JA3 (flag ordinary
# apps and smart-home user agents), DNS (AdGuard's encrypted upstreams), SCADA
# (Home Assistant's Modbus and similar), ICMP info, P2P, games, chat,
# "inappropriate" and Tor. Change them with var.ips.
#
# Only the fields below are written. Everything else in the setting (alert
# suppressions and allow-list entries added in the app, ad blocking, honeypot,
# the content-filtering block page) is read from the console and sent back
# unchanged. Advanced filtering has to be "manual", or the console ignores the
# mode, networks and categories.
# ---------------------------------------------------------------------------
locals {
  # Order matters to the plan: the console keeps the list as sent.
  ips_network_ids = concat(
    [for k in sort(keys(local.networks)) : unifi_network.this[k].id],
    [data.unifi_network.default.id],
  )

  ips_expected = var.ips.mode != "disabled" ? {
    mode       = var.ips.mode
    networks   = concat([for k in sort(keys(local.networks)) : local.networks[k].name], ["Default"])
    categories = var.ips.categories
  } : null
}

# The site's settings. Only the ips section is set here; the provider leaves
# every other section as the console has it.
resource "unifi_setting" "this" {
  ips = {
    ips_mode                      = var.ips.mode
    advanced_filtering_preference = "manual"
    enabled_networks              = local.ips_network_ids
    enabled_categories            = var.ips.categories
    memory_optimized              = true
  }

  lifecycle {
    # Removing it only forgets it (settings can't be deleted), but keep it
    # protected like everything else.
    prevent_destroy = true
  }
}
