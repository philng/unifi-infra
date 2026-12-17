# ---------------------------------------------------------------------------
# Zone-based firewall policies.
#
# "Cannot initiate" needs no policy: the console blocks new connections
# between zones unless a policy allows them, and each allow's return policy
# (create_allow_respond) lets replies back. local.default_block lists those
# pairs, and `mise run verify` checks the console still blocks each one.
#
# Order: the controller evaluates a zone pair's policies in order, and the
# provider can't set it (it appends each new policy to the end of its pair).
# So allows and blocks are two resources, and every block is created after
# every allow: a new pair always comes out allows first. `mise run verify`
# checks the order on the console.
#
# Allow rules set create_allow_respond so the controller adds the return
# policy, except towards External, where the controller rejects it.
#
# Intent (from the network plan + Homelab ask):
#   1. Trusted -> everything: allow
#   2. IoT -> Trusted / Mgmt: blocked by default; IoT -> internet: allow
#   3. Cameras -> home zones: blocked by default; Cameras -> internet: allow
#   4. Home Assistant -> Cameras: allow
#   5. Trusted -> Home Assistant :8123: covered by 1
#   6. Guest: internet only (home zones blocked by default)
#   7. Homelab -> home zones: blocked by default; Homelab -> internet: allow;
#      Trusted and Mgmt can reach Homelab
#   8. HAOS -> Lutron Caseta bridge: allow (only when they are in different zones)
#   9. IoT, Cameras, Guest -> AdGuard on Homelab, DNS (53) only (when AdGuard is set)
#  10. IoT, Cameras, Homelab -> the gateway itself: only DNS, DHCP, NTP and mDNS
#      (var.gateway_lockdown). Guest's Hotspot zone is already limited by UniFi.
#  11. Chosen fixed clients (e.g. a Homelab box) -> Home Assistant, TCP 8123 by
#      default (var.haos_access)
# ---------------------------------------------------------------------------
locals {
  home_zones = ["internal", "trusted", "iot", "cameras", "homelab"]

  # Pairs the console blocks by default, with no policy here (2, 3, 6, 7).
  default_block = concat(
    [for dst in ["trusted", "internal"] : ["iot", dst]],
    [for dst in setsubtract(local.home_zones, ["cameras"]) : ["cameras", dst]],
    [for dst in local.home_zones : ["hotspot", dst]],
    [for dst in setsubtract(local.home_zones, ["homelab"]) : ["homelab", dst]],
  )

  base_policies = merge(
    # 1. Trusted -> all
    { for dst in ["internal", "iot", "cameras", "homelab", "external"] :
      "trusted-to-${dst}" => { action = "ALLOW", src = "trusted", dst = dst }
    },

    # 2. IoT -> internet
    { "iot-to-external" = { action = "ALLOW", src = "iot", dst = "external" } },

    # 3. Cameras -> internet
    { "cameras-to-external" = { action = "ALLOW", src = "cameras", dst = "external" } },

    # 4. HA -> Cameras
    {
      "ha-to-cameras" = {
        action  = "ALLOW", src = var.haos.zone, dst = "cameras"
        src_ips = [local.haos_ip]
      }
    },

    # 7. Homelab -> internet; Mgmt can reach Homelab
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

  # 11. Chosen fixed clients (var.haos_access, e.g. a Homelab box) -> Home
  #     Assistant on the listed TCP ports only, from the client's own address.
  #     Skipped when the client shares HA's zone or is on Trusted (already allowed).
  fixed_client_zone = { trusted = "trusted", iot = "iot", cameras = "cameras", guest = "hotspot", homelab = "homelab", default = "internal" }
  haos_access_policies = {
    for k, a in var.haos_access : "${k}-to-haos" => {
      action   = "ALLOW", src = local.fixed_client_zone[var.fixed_clients[k].network], dst = var.haos.zone
      src_ips  = [local.reservations[k].ip], dst_ips = [local.haos_ip]
      protocol = "tcp", dst_port = join(",", [for p in a.ports : tostring(p)])
    }
    if !contains([var.haos.zone, "trusted"], local.fixed_client_zone[var.fixed_clients[k].network])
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

  # 10. The gateway (Gateway zone) answers on every network's .1, including the
  #     console's web UI, SSH and API. From the untrusted zones only the
  #     services devices need stay open: one block for TCP except DNS, one for
  #     UDP except DNS, DHCP, NTP and mDNS (the mDNS reflector). ICMP, ICMPv6
  #     (IPv6 neighbour discovery) and IGMP are left alone so ping, IPv6 and
  #     multicast keep working. Trusted and Mgmt keep full access.
  gateway_open_ports = { tcp = "53", udp = "53,67,123,5353" }
  gateway_policies = !var.gateway_lockdown ? {} : merge([
    for src in ["iot", "cameras", "homelab"] : {
      for proto, ports in local.gateway_open_ports : "${src}-to-gateway-${proto}" => {
        action       = "BLOCK", src = src, dst = "gateway", protocol = proto
        except_ports = ports
      }
    }
  ]...)

  policies = merge(local.base_policies, local.lutron_policies, local.adguard_policies, local.haos_access_policies, local.gateway_policies)

  # Order inside each zone pair: allows run before blocks (checked by verify).
  policy_pairs = {
    for pair in distinct([for k, p in local.policies : "${p.src}>${p.dst}"]) :
    pair => concat(
      sort([for k, p in local.policies : k if "${p.src}>${p.dst}" == pair && p.action == "ALLOW"]),
      sort([for k, p in local.policies : k if "${p.src}>${p.dst}" == pair && p.action != "ALLOW"]),
    )
  }
}

locals {
  policy_groups = {
    allow = { for k, p in local.policies : k => p if p.action == "ALLOW" }
    block = { for k, p in local.policies : k => p if p.action != "ALLOW" }
  }
}

resource "unifi_firewall_policy" "allow" {
  for_each = local.policy_groups.allow

  name        = "tofu: ${each.key}"
  description = "Managed by OpenTofu (unifi-infra)"
  enabled     = true
  action      = each.value.action
  protocol    = try(each.value.protocol, "all")
  ip_version  = "BOTH"

  create_allow_respond  = each.value.dst != "external"
  connection_state_type = "ALL"

  source = {
    zone_id         = local.zone_ids[each.value.src]
    matching_target = try(each.value.src_ips, null) == null ? "ANY" : "IP"
    ips             = try(each.value.src_ips, null)
  }

  destination = {
    zone_id            = local.zone_ids[each.value.dst]
    matching_target    = try(each.value.dst_ips, null) == null ? "ANY" : "IP"
    ips                = try(each.value.dst_ips, null)
    port_matching_type = try(each.value.dst_port, null) == null ? "ANY" : "SPECIFIC"
    port               = try(tostring(each.value.dst_port), null)
  }
}

resource "unifi_firewall_policy" "block" {
  for_each = local.policy_groups.block

  name        = "tofu: ${each.key}"
  description = "Managed by OpenTofu (unifi-infra)"
  enabled     = true
  action      = each.value.action
  protocol    = try(each.value.protocol, "all")
  ip_version  = "BOTH"

  create_allow_respond  = false
  connection_state_type = "ALL"

  source = {
    zone_id         = local.zone_ids[each.value.src]
    matching_target = "ANY"
  }

  # except_ports blocks every port but these ("Match Opposite" in the app).
  destination = {
    zone_id              = local.zone_ids[each.value.dst]
    matching_target      = "ANY"
    port_matching_type   = try(each.value.except_ports, null) == null ? "ANY" : "SPECIFIC"
    port                 = try(each.value.except_ports, null)
    match_opposite_ports = try(each.value.except_ports, null) != null
  }

  # Created after every allow, so a new zone pair's allows come first.
  depends_on = [unifi_firewall_policy.allow]

  lifecycle {
    precondition {
      condition     = alltrue([for a in ["src_ips", "dst_ips", "dst_port"] : try(each.value[a], null) == null])
      error_message = "Block policies match whole zones: ${each.key} sets addresses or a port (use except_ports)."
    }
    precondition {
      condition     = try(each.value.except_ports, null) == null || contains(["tcp", "udp"], try(each.value.protocol, "all"))
      error_message = "${each.key}: except_ports needs protocol tcp or udp."
    }
  }
}
