# ---------------------------------------------------------------------------
# Networks from the home network plan, plus Homelab.
#
#   Default (Mgmt)  VLAN 1   existing gateway LAN, e.g. 192.168.1.0/24 (imported read-only)
#   Trusted         VLAN 10  <lan_prefix>.10.0/24  phones, laptops
#   IoT             VLAN 20  <lan_prefix>.20.0/24  smart devices, Home Assistant .10, Caseta bridge .11
#   Cameras         VLAN 30  <lan_prefix>.30.0/24  HomeBase (wired), doorbell
#   Guest           VLAN 40  <lan_prefix>.40.0/24  internet only
#   Homelab         VLAN 50  <lan_prefix>.50.0/24  Proxmox guests
#
# The third octet matches the VLAN id. A network that already exists on the
# controller (found by discover.py by name, else by VLAN) keeps its current
# VLAN and subnet at stage 1 and moves to the plan's VLAN and subnet at stage 2.
# A new network whose VLAN is still held by such a network until it moves (e.g.
# Cameras on 30 while an existing IoT sits on 30) is created at stage 3.
# Default (VLAN 1) and WAN networks are never touched.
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
# built-in Hotspot zone, which Guest is pinned to from stage 3.
# ---------------------------------------------------------------------------
locals {
  network_defs = {
    trusted = { name = "Trusted", vlan_id = 10, purpose = "corporate", mdns = true, subnet = null }
    iot     = { name = "IoT", vlan_id = 20, purpose = "corporate", mdns = true, subnet = null }
    cameras = { name = "Cameras", vlan_id = 30, purpose = "corporate", mdns = false, subnet = null }
    guest   = { name = "Guest", vlan_id = 40, purpose = "corporate", mdns = false, subnet = null }
    homelab = { name = "Homelab", vlan_id = var.homelab.vlan_id, purpose = "corporate", mdns = var.homelab_mdns, subnet = var.homelab.subnet }
  }

  # Subnet precedence: set explicitly > derived (<lan_prefix>.<VLAN>.0/24).
  # Before stage 2, a network already on the controller keeps its subnet.
  renumber = var.stage >= 2
  # Adopted (already on the controller). network_vlans is only written for those.
  adopted = setunion(keys(var.discovered.networks), keys(var.discovered.network_vlans))
  network_subnets = {
    for k, n in local.network_defs : k => (
      !local.renumber && n.subnet == null && contains(keys(var.discovered.network_subnets), k)
      ? "${cidrhost(var.discovered.network_subnets[k], 0)}/${split("/", var.discovered.network_subnets[k])[1]}"
      : coalesce(n.subnet, "${var.lan_prefix}.${n.vlan_id}.0/24")
    )
  }

  networks = {
    for k, n in local.network_defs : k => merge(n, {
      subnet = local.network_subnets[k]
      # Before stage 2 an adopted network keeps its current VLAN.
      vlan_id = !local.renumber && contains(keys(var.discovered.network_vlans), k) ? var.discovered.network_vlans[k] : n.vlan_id
    })
  }

  # VLANs that adopted networks still hold until they move at stage 2.
  held_vlans = toset([for k, v in var.discovered.network_vlans : v if v != local.network_defs[k].vlan_id])

  # Networks that exist (or are created) at the current stage.
  active_networks = var.stage < 1 ? {} : {
    for k, n in local.networks : k => n
    if contains(local.adopted, k) || var.stage >= 3 || !contains(local.held_vlans, n.vlan_id)
  }

  # Fixed addresses pinned by DHCP reservations (clients.tf).
  haos_ip    = coalesce(var.haos.ip, cidrhost(local.network_subnets[var.haos.zone], 10))
  lutron_ip  = coalesce(var.lutron_bridge.ip, cidrhost(local.network_subnets[var.lutron_bridge.zone], 11))
  adguard_ip = coalesce(var.adguard.ip, cidrhost(local.network_subnets["homelab"], 53))

  # AdGuard is active from stage 4 (with the reservations) once its MAC is known.
  adguard_on = var.stage >= 4 && local.adguard_mac != null
  # null leaves each network's DNS setting alone.
  dhcp_dns = local.adguard_on && var.adguard.dhcp_dns ? [local.adguard_ip] : null
}

resource "unifi_network" "this" {
  for_each = local.active_networks

  name    = each.value.name
  purpose = each.value.purpose
  vlan_id = each.value.vlan_id
  # Gateway address is .1 of the subnet.
  subnet = "${cidrhost(each.value.subnet, 1)}/${split("/", each.value.subnet)[1]}"

  dhcp_enabled = true
  dhcp_start   = cidrhost(each.value.subnet, 6)
  dhcp_stop    = cidrhost(each.value.subnet, 254)
  dhcp_lease   = 86400
  dhcp_dns     = local.dhcp_dns

  multicast_dns = each.value.mdns
  igmp_snooping = true

  # Zone membership of our custom zones is managed from the zone side
  # (zones.tf). Guest goes into the built-in Hotspot zone, which isn't managed,
  # so it is pinned here. Unset (null) leaves the controller's choice alone.
  firewall_zone_id = each.key == "guest" && var.stage >= 3 ? data.unifi_firewall_zone.builtin["hotspot"].id : null

  lifecycle {
    prevent_destroy = true
    ignore_changes  = [multicast_dns, purpose]
  }
}
