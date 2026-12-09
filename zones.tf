# ---------------------------------------------------------------------------
# Zone-Based Firewall zones.
#
# Built-in zones (Internal, External, Hotspot) are only looked up, never
# managed, so this config cannot rename or delete them. Default/Mgmt stays in
# Internal. Guest is put into Hotspot by its firewall_zone_id (networks.tf).
# Each custom zone holds exactly one of our networks.
# ---------------------------------------------------------------------------
data "unifi_firewall_zone" "builtin" {
  for_each = var.builtin_zone_names
  name     = each.value
}

locals {
  custom_zones = {
    trusted = "Trusted"
    iot     = "IoT"
    cameras = "Cameras"
    homelab = "Homelab"
  }

  # Zone names on the console, by key (verify looks zones up by name).
  zone_names = merge(var.builtin_zone_names, local.custom_zones)

  zone_ids = merge(
    { for k, z in data.unifi_firewall_zone.builtin : k => z.id },
    { for k, z in unifi_firewall_zone.custom : k => z.id },
  )
}

resource "unifi_firewall_zone" "custom" {
  for_each = local.custom_zones

  name        = each.value
  network_ids = [unifi_network.this[each.key].id]

  lifecycle {
    prevent_destroy = true
  }
}
