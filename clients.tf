# DHCP reservations so the firewall policies' fixed IPs stay true.
locals {
  reservations = merge(
    var.haos.mac == null ? {} : {
      haos = { name = "Home Assistant", mac = var.haos.mac, ip = var.haos.ip, network = var.haos.zone }
    },
    var.lutron_bridge.mac == null || var.lutron_bridge.ip == null ? {} : {
      lutron = { name = "Lutron Caseta Bridge", mac = var.lutron_bridge.mac, ip = var.lutron_bridge.ip, network = var.lutron_bridge.zone }
    },
  )
}

resource "unifi_user" "reservation" {
  for_each = var.stage >= 3 ? local.reservations : {}

  name       = each.value.name
  mac        = lower(each.value.mac)
  fixed_ip   = each.value.ip
  network_id = each.value.network == "internal" ? null : unifi_network.this[each.value.network].id

  # Take over the existing client record instead of failing, and never
  # forget the client's history if this resource is removed.
  allow_existing         = true
  skip_forget_on_destroy = true
}
