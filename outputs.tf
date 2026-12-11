output "network_ids" {
  value = { for k, n in unifi_network.this : k => n.id }
}

output "addresses" {
  value = {
    fixed   = { for k, r in local.reservations : "${r.dns}.${var.local_domain}" => r.ip }
    subnets = local.network_subnets
    haos    = local.haos_ip
    lutron  = local.lutron_ip
    adguard = local.adguard_ip
    console = { for r in unifi_dns_record.console : r.name => r.value }
  }
}

output "zone_ids" {
  value = local.zone_ids
}

output "lutron_policy_note" {
  value = (
    var.lutron_bridge.zone == var.haos.zone ? "HAOS and the Lutron bridge share the ${var.haos.zone} zone, so no policy is needed." :
    "HAOS -> Lutron allowed on TCP ${join(", ", [for p in var.lutron_bridge.ports : tostring(p)])}."
  )
}

# What the controller should look like after `apply`.
# scripts/verify.py compares this against the live controller (read-only).
output "expected" {
  value = {
    networks = {
      for k, n in local.networks : n.name => {
        vlan   = n.vlan_id
        subnet = "${cidrhost(n.subnet, 1)}/${split("/", n.subnet)[1]}"
        mdns   = n.mdns
      }
    }
    zones = merge(
      { for k, z in local.custom_zones : z => [local.networks[k].name] },
      { (var.builtin_zone_names.hotspot) = [local.networks["guest"].name] },
    )
    policies = sort([for k, _ in local.policies : "tofu: ${k}"])
    # Zone pairs that mix allows and blocks: names in the order they must run.
    policy_order = [
      for pair, keys in local.policy_pairs : [for k in keys : "tofu: ${k}"]
      if length(distinct([for k in keys : local.policies[k].action])) > 1
    ]
    # Zone pairs whose "cannot initiate" policies restate the console's own
    # default: new connections between zones are blocked unless a policy
    # allows them. verify checks the default without the tofu: policies.
    default_block = [for k in sort([for k, p in local.base_policies : k if try(p.replies, false)]) :
      [local.zone_names[local.base_policies[k].src], local.zone_names[local.base_policies[k].dst]]
    ]
    wlans = merge(
      { for k, w in local.wlans : w.name => local.networks[w.network].name },
      { "${var.ssid_base}-IoT" = local.networks["iot"].name },
    )
    reservations = { for k, r in local.reservations : lower(r.mac) => r.ip }
    dns_names    = { for k, r in local.reservations : lower(r.mac) => "${r.dns}.${var.local_domain}" }
    local_dns = {
      domain  = var.local_domain
      gateway = cidrhost(local.network_subnets["homelab"], 1)
    }
    device_assignments = { for mac, net in var.device_assignments : lower(mac) => net }
    ips                = local.ips_expected
  }
}
