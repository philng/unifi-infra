# ---------------------------------------------------------------------------
# Zone-based firewall policies.
#
# "Cannot initiate" rules are a pair: "<src>-to-<dst>-replies" allows return
# traffic only (RESPOND_ONLY), then "<src>-to-<dst>" blocks everything else, so
# replies to connections opened from the other side still flow. The order is
# pinned by unifi_firewall_zone_policy_order. (Matching NEW/INVALID with
# connection_states isn't usable: provider 1.1.0 reads it back as null.)
# Allow rules set auto_allow_return_traffic so the controller adds the return
# policy, except towards External, where the controller rejects it.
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
#   9. IoT, Cameras, Guest -> AdGuard on Homelab, DNS (53) only (when AdGuard is set)
# ---------------------------------------------------------------------------
locals {
  home_zones = ["internal", "trusted", "iot", "cameras", "homelab"]

  block_new = { replies = true }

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
        src_ips = [local.haos_ip]
      }
    },

    # 5. Trusted -> HA on 8123
    {
      "trusted-to-ha-8123" = {
        action   = "ALLOW", src = "trusted", dst = var.haos.zone
        dst_ips  = [local.haos_ip]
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
    var.lutron_bridge.zone == var.haos.zone ? {} :
    { for p in var.lutron_bridge.ports :
      "haos-to-lutron-${p}" => {
        action   = "ALLOW", src = var.haos.zone, dst = var.lutron_bridge.zone
        src_ips  = [local.haos_ip], dst_ips = [local.lutron_ip]
        protocol = "tcp", dst_port = p
      }
    }
  )

  # Each "cannot initiate" block gets its return-traffic-only allow.
  reply_policies = {
    for k, p in local.base_policies : "${k}-replies" => {
      action = "ALLOW", src = p.src, dst = p.dst, respond_only = true
    } if try(p.replies, false)
  }

  # 9. Every network may use AdGuard (on Homelab) for DNS, and nothing else there.
  #    Trusted and Mgmt can already reach Homelab.
  adguard_policies = !local.adguard_on ? {} : {
    for src in ["iot", "cameras", "hotspot"] : "${src}-to-adguard-dns" => {
      action   = "ALLOW", src = src, dst = "homelab"
      dst_ips  = [local.adguard_ip]
      protocol = "tcp_udp", dst_port = 53
    }
  }

  policies = merge(local.base_policies, local.reply_policies, local.lutron_policies, local.adguard_policies)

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
  for_each = { for k, p in local.policies : k => p if var.stage >= 3 }

  name        = "tofu: ${each.key}"
  description = "Managed by OpenTofu (unifi-infra)"
  enabled     = true
  action      = each.value.action
  protocol    = try(each.value.protocol, "all")
  ip_version  = "BOTH"

  auto_allow_return_traffic = each.value.action == "ALLOW" && each.value.dst != "external" && !try(each.value.respond_only, false)

  connection_state_type = try(each.value.respond_only, false) ? "RESPOND_ONLY" : "ALL"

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

# Pin order for pairs that mix allows and blocks (every "cannot initiate" pair,
# and HAOS -> Lutron when HAOS sits in Homelab and the bridge in IoT).
resource "unifi_firewall_zone_policy_order" "this" {
  for_each = var.stage < 3 ? {} : {
    for pair, keys in local.policy_pairs : pair => keys
    if length(distinct([for k in keys : local.policies[k].action])) > 1
  }

  source_zone_id        = local.zone_ids[split(">", each.key)[0]]
  destination_zone_id   = local.zone_ids[split(">", each.key)[1]]
  before_predefined_ids = [for k in each.value : unifi_firewall_zone_policy.this[k].id]
}
