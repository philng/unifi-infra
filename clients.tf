# DHCP reservations (fixed IPs keyed by MAC), each with a local DNS name
# <name>.<local_domain> (e.g. adguard.home.arpa) that the gateway answers and
# AdGuard forwards to it. Addresses follow one pattern on every network
# (README, Fixed addresses and names):
#   .1        gateway
#   .2-.9     network gear
#   .10-.49   fixed devices (Home Assistant .10, Caseta bridge .11, your own)
#   .50-.99   spare fixed addresses, AdGuard at .53 on Homelab
#   .100-.254 DHCP pool
locals {
  haos_mac    = try(coalesce(var.haos.mac, lookup(var.client_macs, "haos", null)), null)
  lutron_mac  = try(coalesce(var.lutron_bridge.mac, lookup(var.client_macs, "lutron", null)), null)
  adguard_mac = try(coalesce(var.adguard.mac, lookup(var.client_macs, "adguard", null)), null)

  # Default (Mgmt) is imported read-only; it's only looked up when a fixed
  # client lives on it, the console gets a name (below) or IPS covers it
  # (security.tf).
  use_default = var.console_name != null || var.ips.mode != "disabled" || anytrue([for c in values(var.fixed_clients) : c.network == "default"])
  subnet_of   = merge(local.network_subnets, local.use_default ? { default = data.unifi_network.default[0].subnet } : {})

  reservations = merge(
    local.haos_mac == null ? {} : {
      haos = { name = "Home Assistant", dns = "homeassistant", mac = local.haos_mac, ip = local.haos_ip, network = var.haos.zone }
    },
    local.lutron_mac == null ? {} : {
      lutron = { name = "Lutron Caseta Bridge", dns = "caseta", mac = local.lutron_mac, ip = local.lutron_ip, network = var.lutron_bridge.zone }
    },
    local.adguard_mac == null ? {} : {
      adguard = { name = "AdGuard Home", dns = "adguard", mac = local.adguard_mac, ip = local.adguard_ip, network = "homelab" }
    },
    { for k, c in var.fixed_clients : k => {
      name = coalesce(c.label, k), dns = k, mac = c.mac, network = c.network
      ip   = cidrhost(local.subnet_of[c.network], c.host)
    } },
  )

  reserved_ips = [for r in values(local.reservations) : r.ip]
}

data "unifi_network" "default" {
  count = local.use_default ? 1 : 0
  name  = "Default"
}

resource "unifi_user" "reservation" {
  for_each = local.reservations

  name             = each.value.name
  mac              = lower(each.value.mac)
  fixed_ip         = each.value.ip
  local_dns_record = "${each.value.dns}.${var.local_domain}"
  network_id       = each.value.network == "default" ? data.unifi_network.default[0].id : unifi_network.this[each.value.network].id

  # Take over the existing client record instead of failing, and never
  # forget the client's history if this resource is removed.
  allow_existing         = true
  skip_forget_on_destroy = true

  lifecycle {
    precondition {
      condition     = length([for ip in local.reserved_ips : ip if ip == each.value.ip]) == 1
      error_message = "${each.value.ip} (${each.key}) is used by another fixed client: pick another host number."
    }
  }
}

# A name for the console itself, unifi.home.arpa by default, pointing at the
# gateway's address on Default (Mgmt). The console isn't a client, so it gets
# a static DNS record on the gateway instead of a reservation.
resource "unifi_dns_record" "console" {
  count = var.console_name == null ? 0 : 1

  name   = "${var.console_name}.${var.local_domain}"
  type   = "A"
  record = cidrhost(data.unifi_network.default[0].subnet, 1)

  lifecycle {
    precondition {
      condition     = !contains([for r in values(local.reservations) : r.dns], var.console_name)
      error_message = "${var.console_name} is the console's name (console_name): give the fixed client another name."
    }
  }
}
