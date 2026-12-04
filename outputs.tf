output "network_ids" {
  value = { for k, n in unifi_network.this : k => n.id }
}

output "addresses" {
  value = {
    subnets = local.network_subnets
    haos    = local.haos_ip
    lutron  = local.lutron_ip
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
