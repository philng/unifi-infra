# Intrusion prevention (CyberSecure → Protection in the UniFi app) is set by
# `mise run ips` (scripts/ips.py) from var.ips, through the controller API:
# the provider's unifi_setting_ips can't turn it on with current firmware (the
# console answers its update with IPS still off).
#
# Mode "ips" blocks matches; "ids" only logs them. It covers every network,
# Default included. The categories are the real-threat ones (malware, botnet
# control, exploits, scanners, phishing, known-bad hosts). Left out are the
# noisy ones that mostly flag normal home traffic: policy/info/hunting/JA3
# (flag ordinary apps and smart-home user agents), DNS (AdGuard's encrypted
# upstreams), SCADA (Home Assistant's Modbus and similar), ICMP info, P2P,
# games, chat, "inappropriate" and Tor. Change them with var.ips.

# An earlier version managed the setting with unifi_setting_ips. Forget it
# without touching the console.
removed {
  from = unifi_setting_ips.this
  lifecycle {
    destroy = false
  }
}

locals {
  ips_expected = var.ips.mode == "disabled" ? null : {
    mode       = var.ips.mode
    networks   = concat([for n in local.networks : n.name], ["Default"])
    categories = var.ips.categories
  }
}
