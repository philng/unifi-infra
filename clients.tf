# DHCP reservations (fixed IPs keyed by MAC) so the addresses the firewall
# policies point at never change, even after a reboot or lease expiry.
locals {
  haos_mac    = try(coalesce(var.haos.mac, lookup(var.client_macs, "haos", null)), null)
  lutron_mac  = try(coalesce(var.lutron_bridge.mac, lookup(var.client_macs, "lutron", null)), null)
  adguard_mac = try(coalesce(var.adguard.mac, lookup(var.client_macs, "adguard", null)), null)

  reservations = merge(
    local.haos_mac == null ? {} : {
      haos = { name = "Home Assistant", mac = local.haos_mac, ip = local.haos_ip, network = var.haos.zone }
    },
    local.lutron_mac == null ? {} : {
      lutron = { name = "Lutron Caseta Bridge", mac = local.lutron_mac, ip = local.lutron_ip, network = var.lutron_bridge.zone }
    },
    local.adguard_mac == null ? {} : {
      adguard = { name = "AdGuard Home", mac = local.adguard_mac, ip = local.adguard_ip, network = "homelab" }
    },
  )
}

resource "unifi_user" "reservation" {
  for_each = var.stage >= 4 ? local.reservations : {}

  name       = each.value.name
  mac        = lower(each.value.mac)
  fixed_ip   = each.value.ip
  network_id = each.value.network == "internal" ? null : unifi_network.this[each.value.network].id

  # Take over the existing client record instead of failing, and never
  # forget the client's history if this resource is removed.
  allow_existing         = true
  skip_forget_on_destroy = true
}
