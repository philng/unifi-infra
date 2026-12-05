# Non-secret settings. Secrets come from Bitwarden via ./bin/tf (see README).

# SSID name, MACs and anything else that identifies your network are NOT set
# here: this repo is kept safe to publish. The SSID comes from Bitwarden
# (TF_VAR_ssid_base); per-device overrides go in site.auto.tfvars (gitignored).

# New networks are <lan_prefix>.<VLAN>.0/24 (Trusted = 192.168.10.0/24 ...).
# discover.py sets lan_prefix from your current gateway's LAN. Uncomment only
# to override.
# lan_prefix = "192.168"

homelab = {
  vlan_id = 50
}

haos = {
  zone = "iot" # gets host .10 of the IoT subnet (192.168.20.10)
}

# Fixed IPs via DHCP reservations. MACs are found automatically by
# scripts/discover.py (clients.auto.tfvars.json); override in site.auto.tfvars.
lutron_bridge = {
  zone = "iot" # gets host .11 of the IoT subnet (192.168.20.11)
}
