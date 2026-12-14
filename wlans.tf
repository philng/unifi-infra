# ---------------------------------------------------------------------------
# SSIDs from the network plan.
#   "<ssid_base>"        -> Trusted, WPA2/WPA3 transition, visible
#   "<ssid_base>-IoT"    -> IoT, WPA2, 2.4 GHz only. The plan wants a second password (PPSK) that
#                   lands clients on Cameras. `mise run wifi:ppsk`
#                   (scripts/wlan_ppsk.py) sets it through the API after the
#                   SSID exists; this resource then ignores all changes so it
#                   can never strip it.
#   "<ssid_base>-Guest"  -> Guest, client isolation on
# Passphrases come from Bitwarden, one secret each (TF_VAR_wifi_passphrase_*).
# ---------------------------------------------------------------------------
# The default client group ("Default"), which every SSID uses. New SSIDs go
# to all access points (the controller's default); existing ones keep their
# access point setting.
data "unifi_client_qos_rate" "default" {
  name = "Default"
}

locals {
  wlans = {
    home       = { name = var.ssid_base, network = "trusted", wpa3 = true, guest = false, passphrase = var.wifi_passphrase_trusted }
    home_guest = { name = "${var.ssid_base}-Guest", network = "guest", wpa3 = true, guest = true, passphrase = var.wifi_passphrase_guest }
  }
}

resource "unifi_wlan" "this" {
  for_each = local.wlans

  name          = each.value.name
  security      = "wpapsk"
  passphrase    = each.value.passphrase
  network_id    = unifi_network.this[each.value.network].id
  user_group_id = data.unifi_client_qos_rate.default.id

  wpa3 = {
    support    = each.value.wpa3
    transition = each.value.wpa3
  }
  pmf_mode = each.value.wpa3 ? "optional" : "disabled"

  is_guest     = each.value.guest
  l2_isolation = each.value.guest
  # Off so devices on the same Wi-Fi can find each other (a phone and a WiiM,
  # Sonos or Chromecast). With proxy ARP the access points answer address
  # lookups for the devices they know about, and a device they've lost track
  # of stops being reachable. Multicast and Broadcast Control does the same
  # damage but the provider can't set it; `mise run verify` checks it is off.
  proxy_arp = false

  lifecycle {
    prevent_destroy = true
  }
}

resource "unifi_wlan" "home_iot" {
  name          = "${var.ssid_base}-IoT"
  security      = "wpapsk"
  passphrase    = var.wifi_passphrase_iot
  network_id    = unifi_network.this["iot"].id
  user_group_id = data.unifi_client_qos_rate.default.id

  # Plain WPA2 on 2.4 GHz only: many IoT devices cannot join WPA3 or PMF
  # networks, and some fail when the same SSID is also on 5 GHz. Only used at
  # creation (ignore_changes below); `mise run wifi:ppsk` keeps the band set.
  wpa3       = { support = false }
  pmf_mode   = "disabled"
  wlan_bands = ["2g"]

  lifecycle {
    prevent_destroy = true
    # The Cameras PPSK key is set by `mise run wifi:ppsk`. Ignore all drift so
    # an update can never send a WLAN object without it.
    ignore_changes = all
  }
}
