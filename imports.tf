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
  for_each = { for k, id in var.discovered.policies : k => id if contains(keys(local.policy_groups.allow), k) }
  to       = unifi_firewall_policy.allow[each.key]
  id       = each.value
}

import {
  for_each = { for k, id in var.discovered.policies : k => id if contains(keys(local.policy_groups.block), k) }
  to       = unifi_firewall_policy.block[each.key]
  id       = each.value
}

# Clients are imported by MAC, and only once the controller knows them.
import {
  for_each = { for k, r in local.reservations : k => lower(r.mac) if contains(var.discovered.clients, lower(r.mac)) }
  to       = unifi_client.reservation[each.key]
  id       = each.value
}

locals {
  console_record = var.console_name == null ? null : lookup(var.discovered.dns_records, "${var.console_name}.${var.local_domain}", null)
}

import {
  for_each = local.console_record == null ? {} : { console = local.console_record }
  to       = unifi_dns_record.console[0]
  id       = each.value
}

# The site's settings always exist; they're adopted, never created.
import {
  for_each = var.discovered.settings_site == null ? {} : { this = var.discovered.settings_site }
  to       = unifi_setting.this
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
