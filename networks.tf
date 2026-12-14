# ---------------------------------------------------------------------------
# Networks from the home network plan, plus Homelab.
#
#   Default (Mgmt)  VLAN 1   existing gateway LAN, e.g. 192.168.1.0/24 (imported read-only)
#   Trusted         VLAN 10  <lan_prefix>.10.0/24  phones, laptops
#   IoT             VLAN 20  <lan_prefix>.20.0/24  smart devices, Home Assistant .10, Caseta bridge .11
#   Cameras         VLAN 30  <lan_prefix>.30.0/24  eufy HomeBase (its cameras connect to it), doorbell
#   Guest           VLAN 40  <lan_prefix>.40.0/24  internet only
#   Homelab         VLAN 50  <lan_prefix>.50.0/24  Proxmox guests
#
# The third octet matches the VLAN id. Default (VLAN 1) and WAN networks are
# never touched.
#
# mDNS (the gateway's mDNS reflector) is enabled on Trusted and IoT so phones
# can discover IoT devices across VLANs. The value is only sent when a network
# is created: some consoles keep mDNS on regardless of what the API sends, so
# later drift is ignored instead of showing up in every plan (verify reports it).
#
# Guest is created as a normal ("corporate") network. On Zone-Based Firewall
# consoles the controller derives purpose from the zone: it saved Guest as
# corporate while it sat in Internal and switched it to "guest" once it moved
# into Hotspot. purpose can only change by recreating the network, so it is
# set at creation and then ignored. What keeps Guest internet-only is the
# built-in Hotspot zone, which Guest is pinned to.
# ---------------------------------------------------------------------------
locals {
  network_defs = {
    trusted = { name = "Trusted", vlan_id = 10, purpose = "corporate", mdns = true, subnet = null }
    iot     = { name = "IoT", vlan_id = 20, purpose = "corporate", mdns = true, subnet = null }
    cameras = { name = "Cameras", vlan_id = 30, purpose = "corporate", mdns = false, subnet = null }
    guest   = { name = "Guest", vlan_id = 40, purpose = "corporate", mdns = false, subnet = null }
    homelab = { name = "Homelab", vlan_id = var.homelab.vlan_id, purpose = "corporate", mdns = var.homelab_mdns, subnet = var.homelab.subnet }
  }

  # Subnet: set explicitly, else <lan_prefix>.<VLAN>.0/24.
  network_subnets = { for k, n in local.network_defs : k => coalesce(n.subnet, "${var.lan_prefix}.${n.vlan_id}.0/24") }

  networks = { for k, n in local.network_defs : k => merge(n, { subnet = local.network_subnets[k] }) }

  # Fixed addresses pinned by DHCP reservations (clients.tf).
  haos_ip    = coalesce(var.haos.ip, cidrhost(local.network_subnets[var.haos.zone], 10))
  lutron_ip  = coalesce(var.lutron_bridge.ip, cidrhost(local.network_subnets[var.lutron_bridge.zone], 11))
  adguard_ip = coalesce(var.adguard.ip, cidrhost(local.network_subnets["homelab"], 53))

  # AdGuard is active once its MAC is known.
  adguard_on = local.adguard_mac != null
  # DHCP DNS: AdGuard first, then the network's own gateway (.1) so names still
  # resolve if AdGuard is down. false leaves each network's DNS setting alone.
  dhcp_dns_on = local.adguard_on && var.adguard.dhcp_dns
}

resource "unifi_network" "this" {
  for_each = local.networks

  name    = each.value.name
  purpose = each.value.purpose
  vlan    = each.value.vlan_id
  # Gateway address is .1 of the subnet.
  subnet = "${cidrhost(each.value.subnet, 1)}/${split("/", each.value.subnet)[1]}"

  dhcp_server = {
    enabled   = true
    start     = cidrhost(each.value.subnet, 100) # .2-.99 stay free for fixed addresses (clients.tf)
    stop      = cidrhost(each.value.subnet, 254)
    leasetime = "24h0m0s"
    # null leaves the network's DNS setting as the controller has it.
    dns = local.dhcp_dns_on ? {
      enabled = true
      servers = concat([local.adguard_ip], var.adguard.fallback_dns ? [cidrhost(each.value.subnet, 1)] : [])
    } : null
  }
  # The gateway registers each DHCP client's hostname as <hostname>.home.arpa,
  # so Proxmox guests and other devices get a name without a fixed address.
  domain_name = var.local_domain

  multicast_dns = each.value.mdns
  # IGMP snooping ("Multicast Filtering" in the app) is off on Trusted. With
  # no IGMP querier on the network, switches and access points stop sending
  # multicast to a device a few minutes after it joined, and the phone apps
  # of speakers and casting devices (WiiM, Sonos, Chromecast) find them over
  # UPnP/SSDP multicast. Trusted is where those devices live (README).
  igmp_snooping = each.key != "trusted"

  # Zone membership of our custom zones is managed from the zone side
  # (zones.tf). Guest goes into the built-in Hotspot zone, which isn't managed,
  # so it is pinned here. Unset (null) leaves the controller's choice alone.
  firewall_zone_id = each.key == "guest" ? data.unifi_firewall_zone.builtin["hotspot"].id : null

  lifecycle {
    prevent_destroy = true
    ignore_changes  = [multicast_dns, purpose]
  }
}
