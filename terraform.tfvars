# Non-secret settings. Secrets come from Bitwarden via ./bin/tf (see README).

# Rollout stage, raise one step at a time: 0 import only, 1 networks,
# 2 zones + firewall, 3 SSIDs + reservations, 4 HomeBase port.
stage = 0

ssid_base = "MyRouterFast"

# New networks are <lan_prefix>.<VLAN>.0/24 (Trusted = 192.168.10.0/24 ...).
# discover.py sets lan_prefix from your current gateway's LAN, and networks
# that already exist keep their subnet. Uncomment only to override.
# lan_prefix = "192.168"

homelab = {
  vlan_id = 50
}

haos = {
  zone = "iot" # gets host .10 of the IoT subnet (192.168.20.10)
  # mac = "aa:bb:cc:dd:ee:ff"  # override; normally found by discover.py
}

# Fixed IPs via DHCP reservations. MACs are found automatically by
# scripts/discover.py (clients.auto.tfvars.json); set mac here only to override.
lutron_bridge = {
  zone = "iot" # gets host .11 of the IoT subnet (192.168.20.11)
  # mac  = "aa:bb:cc:dd:ee:ff"
}

homebase_port = {
  # switch_mac  = "aa:bb:cc:dd:ee:ff"  # UniFi switch (or UCG Fiber) the HomeBase plugs into
  # port_number = 5
}
