# ---------------------------------------------------------------------------
# SSIDs from the network plan.
#   "<ssid_base>"        -> Trusted, WPA2/WPA3 transition, visible
#   "<ssid_base>-IoT"    -> IoT, WPA2, 2.4 GHz only. The plan wants a second password (PPSK) that
#                   lands clients on Cameras. The provider has no PPSK support,
#                   so `mise run wifi:ppsk` (scripts/wlan_ppsk.py) sets it through
#                   the API after the SSID exists; this resource then ignores
#                   all changes so it can never strip it.
#   "<ssid_base>-Guest"  -> Guest, client isolation on
# Passphrases come from Bitwarden, one secret each (TF_VAR_wifi_passphrase_*).
# ---------------------------------------------------------------------------
data "unifi_user_group" "default" {}
data "unifi_ap_group" "default" {}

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
  user_group_id = data.unifi_user_group.default.id
  ap_group_ids  = [data.unifi_ap_group.default.id]

  wpa3_support    = each.value.wpa3
  wpa3_transition = each.value.wpa3
  pmf_mode        = each.value.wpa3 ? "optional" : "disabled"

  is_guest     = each.value.guest
  l2_isolation = each.value.guest

  lifecycle {
    prevent_destroy = true
  }
}

resource "unifi_wlan" "home_iot" {
  name          = "${var.ssid_base}-IoT"
  security      = "wpapsk"
  passphrase    = var.wifi_passphrase_iot
  network_id    = unifi_network.this["iot"].id
  user_group_id = data.unifi_user_group.default.id
  ap_group_ids  = [data.unifi_ap_group.default.id]

  # Plain WPA2 on 2.4 GHz only: many IoT devices cannot join WPA3 or PMF
  # networks, and some fail when the same SSID is also on 5 GHz. Only used at
  # creation (ignore_changes below); `mise run wifi:ppsk` keeps the band set.
  wpa3_support = false
  pmf_mode     = "disabled"
  wlan_bands   = ["2g"]

  lifecycle {
    prevent_destroy = true
    # The Cameras PPSK key is set by `mise run wifi:ppsk` (no provider support). Ignore
    # all drift so an update can never send a WLAN object without it.
    ignore_changes = all
  }
}

# home_iot used to be created only from a rollout stage on (count).
moved {
  from = unifi_wlan.home_iot[0]
  to   = unifi_wlan.home_iot
}
