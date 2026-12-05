# ---------------------------------------------------------------------------
# Adopt objects that already exist on the controller and match this config
# (same VLAN, SSID or zone name) instead of creating duplicates. IDs come from
# discovered.auto.tfvars.json (scripts/discover.py). Once an object is in the
# state these are no-ops; they matter when the state has to be rebuilt.
#
# Everything else that already exists is imported read-only by
# existing_imports.tf + existing.generated.tf (see README, Rebuilding the state).
# ---------------------------------------------------------------------------
import {
  for_each = var.discovered.networks
  to       = unifi_network.this[each.key]
  id       = each.value
}

import {
  for_each = var.discovered.zones
  to       = unifi_firewall_zone.custom[each.key]
  id       = each.value
}

import {
  for_each = var.discovered.policies
  to       = unifi_firewall_zone_policy.this[each.key]
  id       = each.value
}

import {
  for_each = { for k, v in var.discovered.wlans : k => v if k != "home_iot" }
  to       = unifi_wlan.this[each.key]
  id       = each.value
}

import {
  for_each = contains(keys(var.discovered.wlans), "home_iot") ? { home_iot = var.discovered.wlans["home_iot"] } : {}
  to       = unifi_wlan.home_iot
  id       = each.value
}
