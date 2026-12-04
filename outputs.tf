output "network_ids" {
  value = { for k, n in unifi_network.this : k => n.id }
}

output "addresses" {
  value = {
    subnets = local.network_subnets
    haos    = local.haos_ip
    lutron  = local.lutron_ip
    adguard = local.adguard_ip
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

# What the controller should look like after `apply` at the current stage.
# scripts/verify.py compares this against the live controller (read-only).
output "expected" {
  value = {
    stage = var.stage
    # Existing networks this config adopts (checked at every stage, even 0).
    adopted_networks = var.discovered.networks
    networks = {
      for k, n in local.active_networks : n.name => {
        vlan   = n.vlan_id
        subnet = "${cidrhost(n.subnet, 1)}/${split("/", n.subnet)[1]}"
        mdns   = n.mdns
      }
    }
    zones = var.stage < 3 ? {} : merge(
      { for k, z in local.custom_zones : z => [local.networks[k].name] },
      { (var.builtin_zone_names.hotspot) = [local.networks["guest"].name] },
    )
    policies = var.stage < 3 ? [] : sort([for k, _ in local.policies : "tofu: ${k}"])
    wlans = var.stage < 4 ? {} : merge(
      { for k, w in local.wlans : w.name => local.networks[w.network].name },
      { "${var.ssid_base}-IoT" = local.networks["iot"].name },
    )
    reservations = var.stage < 4 ? {} : { for k, r in local.reservations : lower(r.mac) => r.ip }
    homebase_port = !local.manage_homebase_port ? null : {
      switch_mac = lower(var.homebase_port.switch_mac)
      port       = var.homebase_port.port_number
      network    = local.networks["cameras"].name
    }
    device_assignments = { for mac, net in var.device_assignments : lower(mac) => net }
  }
}
