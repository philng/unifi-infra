# Intrusion prevention (CyberSecure → Protection in the UniFi app).
#
# The setting already exists on the console, so it's imported first: anything
# not set here (ad blocking, DNS filters, honeypots, alert suppressions you
# add in the app) keeps its current value instead of being cleared.
#
# Mode "ips" blocks matches; "ids" only logs them. It covers every network,
# Default included. The categories are the real-threat ones (malware, botnet
# control, exploits, scanners, phishing, known-bad hosts). Left out are the
# noisy ones that mostly flag normal home traffic: policy/info/hunting/JA3
# (flag ordinary apps and smart-home user agents), DNS (AdGuard's encrypted
# upstreams), SCADA (Home Assistant's Modbus and similar), ICMP info, P2P,
# games, chat, "inappropriate" and Tor. Change them with var.ips.
import {
  for_each = var.ips.mode == "disabled" || !var.ips_import ? {} : { this = "default:ips" }
  to       = unifi_setting_ips.this[0]
  id       = each.value
}

resource "unifi_setting_ips" "this" {
  count = var.ips.mode == "disabled" ? 0 : 1

  ips_mode           = var.ips.mode
  enabled_networks   = concat([for n in unifi_network.this : n.id], [data.unifi_network.default[0].id])
  enabled_categories = var.ips.categories
  restrict_torrents  = false
  memory_optimized   = false

  lifecycle {
    prevent_destroy = true
  }
}
