# ---------------------------------------------------------------------------
# Zone-based firewall policies.
#
# "Cannot initiate" rules block only NEW/INVALID connections, so replies to
# connections opened from the other side still flow. Allow rules also set
# auto_allow_return_traffic so the controller adds the return policy.
#
# Intent (from the network plan + Homelab ask):
#   1. Trusted -> everything: allow
#   2. IoT -> Trusted / Mgmt: block
#   3. Cameras -> internal: block; Cameras -> internet: allow
#   4. Home Assistant -> Cameras: allow
#   5. Trusted -> Home Assistant :8123: allow (also covered by 1; kept explicit)
#   6. Guest: internet only
#   7. Homelab cannot initiate to home zones; Trusted and Mgmt can reach Homelab
#   8. HAOS -> Lutron Caseta bridge: allow (only when they are in different zones)
# ---------------------------------------------------------------------------
locals {
  home_zones = ["internal", "trusted", "iot", "cameras", "homelab"]

  block_new = { states = ["NEW", "INVALID"] }

  base_policies = merge(
    # 1. Trusted -> all
    { for dst in ["internal", "iot", "cameras", "homelab", "external"] :
      "trusted-to-${dst}" => { action = "ALLOW", src = "trusted", dst = dst }
    },

    # 2. IoT -> Trusted / Mgmt
    { for dst in ["trusted", "internal"] :
      "iot-to-${dst}" => merge(local.block_new, { action = "BLOCK", src = "iot", dst = dst })
    },
    { "iot-to-external" = { action = "ALLOW", src = "iot", dst = "external" } },

    # 3. Cameras -> internal block, internet allow
    { for dst in setsubtract(local.home_zones, ["cameras"]) :
      "cameras-to-${dst}" => merge(local.block_new, { action = "BLOCK", src = "cameras", dst = dst })
    },
    { "cameras-to-external" = { action = "ALLOW", src = "cameras", dst = "external" } },

    # 4. HA -> Cameras
    {
      "ha-to-cameras" = {
        action  = "ALLOW", src = var.haos.zone, dst = "cameras"
        src_ips = [var.haos.ip]
      }
    },

    # 5. Trusted -> HA on 8123
    {
      "trusted-to-ha-8123" = {
        action   = "ALLOW", src = "trusted", dst = var.haos.zone
        dst_ips  = [var.haos.ip]
        protocol = "tcp", dst_port = 8123
      }
    },

    # 6. Guest (Hotspot zone) -> home zones blocked; internet stays allowed by default
    { for dst in local.home_zones :
      "guest-to-${dst}" => merge(local.block_new, { action = "BLOCK", src = "hotspot", dst = dst })
    },

    # 7. Homelab: cannot initiate into home; internet allowed; Mgmt can reach it
    { for dst in setsubtract(local.home_zones, ["homelab"]) :
      "homelab-to-${dst}" => merge(local.block_new, { action = "BLOCK", src = "homelab", dst = dst })
    },
    { "homelab-to-external" = { action = "ALLOW", src = "homelab", dst = "external" } },
    { "internal-to-homelab" = { action = "ALLOW", src = "internal", dst = "homelab" } },
  )

  # 8. HAOS -> Lutron bridge, one policy per port.
  lutron_policies = (
    var.lutron_bridge.ip == null || var.lutron_bridge.zone == var.haos.zone ? {} :
    { for p in var.lutron_bridge.ports :
      "haos-to-lutron-${p}" => {
        action   = "ALLOW", src = var.haos.zone, dst = var.lutron_bridge.zone
        src_ips  = [var.haos.ip], dst_ips = [var.lutron_bridge.ip]
        protocol = "tcp", dst_port = p
      }
    }
  )

  policies = merge(local.base_policies, local.lutron_policies)

  # Order inside each zone pair: specific allows run before blocks.
  policy_pairs = {
    for pair in distinct([for k, p in local.policies : "${p.src}>${p.dst}"]) :
    pair => concat(
      sort([for k, p in local.policies : k if "${p.src}>${p.dst}" == pair && p.action == "ALLOW"]),
      sort([for k, p in local.policies : k if "${p.src}>${p.dst}" == pair && p.action != "ALLOW"]),
    )
  }
}

resource "unifi_firewall_zone_policy" "this" {
  for_each = { for k, p in local.policies : k => p if var.stage >= 2 }

  name        = "tofu: ${each.key}"
  description = "Managed by OpenTofu (unifi-infra)"
  enabled     = true
  action      = each.value.action
  protocol    = try(each.value.protocol, "all")
  ip_version  = "BOTH"

  auto_allow_return_traffic = each.value.action == "ALLOW"

  connection_state_type = can(each.value.states) ? "CUSTOM" : "ALL"
  connection_states     = try(each.value.states, null)

  source = {
    zone_id = local.zone_ids[each.value.src]
    ips     = try(each.value.src_ips, null)
  }

  destination = {
    zone_id = local.zone_ids[each.value.dst]
    ips     = try(each.value.dst_ips, null)
    port    = try(each.value.dst_port, null)
  }
}

# Pin order only for pairs that mix allows and blocks (e.g. HAOS -> Lutron
# when HAOS sits in Homelab and the bridge in IoT).
resource "unifi_firewall_zone_policy_order" "this" {
  for_each = var.stage < 2 ? {} : {
    for pair, keys in local.policy_pairs : pair => keys
    if length(distinct([for k in keys : local.policies[k].action])) > 1
  }

  source_zone_id        = local.zone_ids[split(">", each.key)[0]]
  destination_zone_id   = local.zone_ids[split(">", each.key)[1]]
  before_predefined_ids = [for k in each.value : unifi_firewall_zone_policy.this[k].id]
}
