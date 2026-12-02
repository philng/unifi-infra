# ---------------------------------------------------------------------------
# Networks from the home network plan, plus Homelab.
#
#   Default (Mgmt)  VLAN 1   192.168.1.0/24  UniFi gear only (existing, imported read-only)
#   Trusted         VLAN 10  10.0.10.0/24    phones, laptops
#   IoT             VLAN 20  10.0.20.0/24    smart devices, Home Assistant 10.0.20.10
#   Cameras         VLAN 30  10.0.30.0/24    HomeBase (wired), doorbell
#   Guest           VLAN 40  10.0.40.0/24    internet only
#   Homelab         VLAN 50  10.0.50.0/24    Proxmox guests
#
# mDNS (the gateway's mDNS reflector) is enabled on Trusted and IoT so phones
# can discover IoT devices across VLANs.
# ---------------------------------------------------------------------------
locals {
  networks = {
    trusted = { name = "Trusted", vlan_id = 10, subnet = "10.0.10.0/24", purpose = "corporate", mdns = true }
    iot     = { name = "IoT", vlan_id = 20, subnet = "10.0.20.0/24", purpose = "corporate", mdns = true }
    cameras = { name = "Cameras", vlan_id = 30, subnet = "10.0.30.0/24", purpose = "corporate", mdns = false }
    guest   = { name = "Guest", vlan_id = 40, subnet = "10.0.40.0/24", purpose = "guest", mdns = false }
    homelab = { name = "Homelab", vlan_id = var.homelab.vlan_id, subnet = var.homelab.subnet, purpose = "corporate", mdns = var.homelab_mdns }
  }
}

resource "unifi_network" "this" {
  for_each = var.stage >= 1 ? local.networks : {}

  name    = each.value.name
  purpose = each.value.purpose
  vlan_id = each.value.vlan_id
  # Gateway address is .1 of the subnet.
  subnet = "${cidrhost(each.value.subnet, 1)}/${split("/", each.value.subnet)[1]}"

  dhcp_enabled = true
  dhcp_start   = cidrhost(each.value.subnet, 6)
  dhcp_stop    = cidrhost(each.value.subnet, 254)
  dhcp_lease   = 86400

  multicast_dns = each.value.mdns
  igmp_snooping = true

  # Zone membership is managed from the zone side (zones.tf), so
  # firewall_zone_id is deliberately left unset here.

  lifecycle {
    prevent_destroy = true
  }
}
