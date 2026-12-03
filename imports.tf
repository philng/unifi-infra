# ---------------------------------------------------------------------------
# Adopt objects that already exist on the controller and match this config
# (same VLAN, SSID or zone name) instead of creating duplicates. IDs come from
# discovered.auto.tfvars.json (scripts/discover.py). Each import waits for the
# stage that manages that object.
#
# Everything else that already exists is imported read-only by
# existing_imports.tf + existing.generated.tf (see README, stage 0).
# ---------------------------------------------------------------------------
import {
  for_each = var.stage >= 1 ? var.discovered.networks : {}
  to       = unifi_network.this[each.key]
  id       = each.value
}

import {
  for_each = var.stage >= 2 ? var.discovered.zones : {}
  to       = unifi_firewall_zone.custom[each.key]
  id       = each.value
}

import {
  for_each = var.stage >= 2 ? var.discovered.policies : {}
  to       = unifi_firewall_zone_policy.this[each.key]
  id       = each.value
}

import {
  for_each = var.stage >= 3 ? { for k, v in var.discovered.wlans : k => v if k != "home_iot" } : {}
  to       = unifi_wlan.this[each.key]
  id       = each.value
}

import {
  for_each = var.stage >= 3 && contains(keys(var.discovered.wlans), "home_iot") ? { home_iot = var.discovered.wlans["home_iot"] } : {}
  to       = unifi_wlan.home_iot[0]
  id       = each.value
}

import {
  for_each = local.manage_homebase_port && var.discovered.homebase_switch_id != null ? { switch = var.discovered.homebase_switch_id } : {}
  to       = unifi_device.homebase_switch[0]
  id       = each.value
}
